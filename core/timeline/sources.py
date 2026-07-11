"""Pluggable timeline event sources.

Each :class:`TimelineSource` knows how to turn one kind of already-acquired
data (evidence rows, acquisition runs, device registration) into
:class:`~core.timeline.models.TimelineEvent` objects, incrementally: given
the watermark cursor left over from its last run (in ``context``), it
returns only *new* events plus the cursor to persist for next time. None
of this depends on the UI, and none of it re-derives evidence
classification or hashing logic -- it only reads already-computed
database rows.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Optional, Tuple

from core.timeline.models import SEVERITY_WARNING, TimelineEvent
from database.case_manager import get_device_record
from database.repositories.acquisition_repository import AcquisitionRepository
from database.repositories.evidence_repository import EvidenceRepository

#: Category used by EvidenceClassifier for APK/application artifacts; kept
#: as a local constant instead of importing the classifier just for a
#: string literal already used consistently across the app.
_APPLICATIONS_CATEGORY = "Applications"

#: Cursor sentinel for sources that only ever emit a fixed, one-time batch
#: of events per (case, device) -- there is nothing to increment further.
DONE_CURSOR = "done"


@dataclass
class TimelineBuildContext:
    """Everything a :class:`TimelineSource` needs for one incremental build pass."""

    case_number: str
    device_uid: str
    case_id: Optional[int]
    device_id: Optional[int]
    watermark_cursor: Optional[str]
    evidence_repository: EvidenceRepository
    acquisition_repository: AcquisitionRepository


class TimelineSource(ABC):
    """Base class for a pluggable timeline event generator."""

    #: Unique, stable identifier stored in ``timeline_sources.source_name``.
    name: str = "base"

    @abstractmethod
    def generate(self, context: TimelineBuildContext) -> Tuple[List[TimelineEvent], Optional[str]]:
        """Return ``(new_events, new_watermark_cursor)`` for this build pass."""
        raise NotImplementedError


class EvidenceFileEventsSource(TimelineSource):
    """Generates file-lifecycle events from newly registered evidence rows.

    Incremental cursor: the highest ``evidence.id`` already processed
    (evidence IDs are monotonically increasing autoincrement, so this is a
    robust "since last time" marker independent of any clock).
    """

    name = "evidence_file_events"

    def generate(self, context: TimelineBuildContext) -> Tuple[List[TimelineEvent], Optional[str]]:
        last_id = int(context.watermark_cursor) if context.watermark_cursor else 0
        records = context.evidence_repository.filter(
            case_number=context.case_number,
            device_uid=context.device_uid,
            min_id=last_id,
            order_by="id ASC",
        )
        if not records:
            return [], context.watermark_cursor

        events: List[TimelineEvent] = []
        for record in records:
            events.extend(self._events_for_record(context, record))

        new_cursor = str(max(record["id"] for record in records))
        return events, new_cursor

    def _events_for_record(self, context: TimelineBuildContext, record: dict) -> List[TimelineEvent]:
        evidence_id = record["id"]
        filename = record.get("filename") or ""
        category = record.get("category")
        collector_name = record.get("collector_name")
        artifact_type = record.get("artifact_type")
        sha256 = record.get("sha256")
        source_file = record.get("path") or record.get("destination_path")
        metadata = {"filename": filename, "size": record.get("size")}

        def make_event(event_type: str, timestamp: Optional[str], title: str, description: str) -> Optional[TimelineEvent]:
            if not timestamp:
                return None
            return TimelineEvent(
                case_number=context.case_number,
                device_uid=context.device_uid,
                case_id=context.case_id,
                device_id=context.device_id,
                evidence_id=evidence_id,
                event_timestamp_utc=timestamp,
                source=self.name,
                collector_name=collector_name,
                artifact_type=artifact_type,
                category=category,
                event_type=event_type,
                title=title,
                description=description,
                source_file=source_file,
                evidence_reference=sha256,
                metadata=metadata,
                dedup_key=f"evidence:{evidence_id}:{event_type}",
            )

        candidates = [
            make_event("file_created", record.get("created_time"), f"File created: {filename}", f"{filename} was created on the device."),
            make_event("file_modified", record.get("modified_time"), f"File modified: {filename}", f"{filename} was last modified on the device."),
            make_event("file_accessed", record.get("accessed_time"), f"File accessed: {filename}", f"{filename} was last accessed on the device."),
            make_event(
                "evidence_registered",
                record.get("acquired_time"),
                f"Evidence registered: {filename}",
                f"{filename} was acquired and registered as evidence (collector: {collector_name or 'unknown'}).",
            ),
        ]
        if category == _APPLICATIONS_CATEGORY:
            # Best-effort: the on-device install time isn't captured by the
            # current package collector, so this uses the local acquisition
            # copy's created_time as the closest available proxy.
            candidates.append(
                make_event(
                    "application_installed",
                    record.get("created_time"),
                    f"Application artifact acquired: {filename}",
                    f"Application artifact {filename} was found on the device.",
                )
            )

        return [event for event in candidates if event is not None]


class AcquisitionLifecycleEventsSource(TimelineSource):
    """Generates "Acquisition Started"/"Acquisition Completed" events from the ``acquisitions`` table.

    Incremental cursor: the highest ``acquisitions.acquisition_id`` already processed.
    """

    name = "acquisition_lifecycle"

    def generate(self, context: TimelineBuildContext) -> Tuple[List[TimelineEvent], Optional[str]]:
        last_id = int(context.watermark_cursor) if context.watermark_cursor else 0
        runs = context.acquisition_repository.list_by_case(context.case_number)
        relevant = sorted(
            (run for run in runs if run.get("device_uid") == context.device_uid and run["acquisition_id"] > last_id),
            key=lambda run: run["acquisition_id"],
        )
        if not relevant:
            return [], context.watermark_cursor

        events: List[TimelineEvent] = []
        for run in relevant:
            acquisition_id = run["acquisition_id"]
            profile = run.get("profile") or "unknown"
            events.append(
                TimelineEvent(
                    case_number=context.case_number,
                    device_uid=context.device_uid,
                    case_id=context.case_id,
                    device_id=context.device_id,
                    event_timestamp_utc=run["started_at"],
                    source=self.name,
                    event_type="acquisition_started",
                    title=f"Acquisition started ({profile})",
                    description=f"Acquisition profile '{profile}' started.",
                    metadata={"acquisition_id": acquisition_id, "profile": profile},
                    dedup_key=f"acquisition:{acquisition_id}:acquisition_started",
                )
            )
            if run.get("completed_at"):
                status = run.get("status") or "completed"
                events.append(
                    TimelineEvent(
                        case_number=context.case_number,
                        device_uid=context.device_uid,
                        case_id=context.case_id,
                        device_id=context.device_id,
                        event_timestamp_utc=run["completed_at"],
                        source=self.name,
                        event_type="acquisition_completed",
                        title=f"Acquisition completed ({profile})",
                        description=(
                            f"Acquisition finished with status '{status}': "
                            f"{run.get('files_acquired', 0)} files acquired."
                        ),
                        severity=SEVERITY_WARNING if status == "completed_with_errors" else "Info",
                        metadata={
                            "acquisition_id": acquisition_id,
                            "status": status,
                            "files_acquired": run.get("files_acquired"),
                            "total_size": run.get("total_size"),
                        },
                        dedup_key=f"acquisition:{acquisition_id}:acquisition_completed",
                    )
                )

        new_cursor = str(max(run["acquisition_id"] for run in relevant))
        return events, new_cursor


class DeviceLifecycleEventsSource(TimelineSource):
    """Generates one-time "Device Connected"/"Device Information" events from the ``devices`` table.

    The current schema only records a device's registration time, not a
    log of repeated connections, so this source's cursor is a simple
    once-only flag (``DONE_CURSOR``) rather than an incrementing ID.
    """

    name = "device_lifecycle"

    def generate(self, context: TimelineBuildContext) -> Tuple[List[TimelineEvent], Optional[str]]:
        if context.watermark_cursor == DONE_CURSOR:
            return [], context.watermark_cursor

        device_record = get_device_record(context.case_number, context.device_uid)
        if not device_record:
            return [], context.watermark_cursor

        registered_at = device_record.get("created_at")
        if not registered_at:
            return [], DONE_CURSOR

        model = device_record.get("model") or context.device_uid
        events = [
            TimelineEvent(
                case_number=context.case_number,
                device_uid=context.device_uid,
                case_id=context.case_id,
                device_id=context.device_id,
                event_timestamp_utc=registered_at,
                source=self.name,
                event_type="device_connected",
                title=f"Device connected: {model}",
                description="Device was registered for acquisition in this case.",
                dedup_key=f"device:{context.case_number}:{context.device_uid}:device_connected",
            ),
            TimelineEvent(
                case_number=context.case_number,
                device_uid=context.device_uid,
                case_id=context.case_id,
                device_id=context.device_id,
                event_timestamp_utc=registered_at,
                source=self.name,
                event_type="device_information",
                title="Device information recorded",
                description=(
                    f"Model: {device_record.get('model') or 'Unknown'}, "
                    f"Manufacturer: {device_record.get('manufacturer') or 'Unknown'}, "
                    f"Android: {device_record.get('android_version') or 'Unknown'}, "
                    f"Serial: {device_record.get('serial') or 'Unknown'}"
                ),
                metadata={
                    "model": device_record.get("model"),
                    "manufacturer": device_record.get("manufacturer"),
                    "android_version": device_record.get("android_version"),
                    "serial": device_record.get("serial"),
                },
                dedup_key=f"device:{context.case_number}:{context.device_uid}:device_information",
            ),
        ]
        return events, DONE_CURSOR


#: The default set of sources every TimelineBuilder runs unless overridden
#: (e.g. by a test injecting a fake source).
DEFAULT_SOURCES: Tuple[TimelineSource, ...] = (
    EvidenceFileEventsSource(),
    AcquisitionLifecycleEventsSource(),
    DeviceLifecycleEventsSource(),
)
