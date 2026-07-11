"""Orchestrates running every :class:`~core.timeline.sources.TimelineSource` for one case/device.

``TimelineBuilder.build()`` is the incremental-build entry point: for each
registered source it loads that source's saved watermark, asks the source
for only the events newer than that watermark, inserts them (safe against
duplicates via ``dedup_key``), and advances the watermark. Calling
``build()`` again immediately afterward -- with no new acquisition
activity in between -- inserts zero new events and does no wasted
re-scanning work.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from core.timeline.sources import DEFAULT_SOURCES, TimelineBuildContext, TimelineSource
from database.case_manager import get_device_record, load_case
from database.repositories.acquisition_repository import AcquisitionRepository
from database.repositories.evidence_repository import EvidenceRepository
from database.repositories.timeline_repository import TimelineRepository
from database.repositories.timeline_source_repository import TimelineSourceRepository


class TimelineBuilder:
    """Runs the registered timeline sources for a case/device and persists their output."""

    def __init__(self, db_path: Optional[str] = None, sources: Optional[Sequence[TimelineSource]] = None) -> None:
        self.db_path = db_path
        self.timeline_repository = TimelineRepository(db_path)
        self.source_repository = TimelineSourceRepository(db_path)
        self.evidence_repository = EvidenceRepository(db_path)
        self.acquisition_repository = AcquisitionRepository(db_path)
        self.sources: Sequence[TimelineSource] = sources if sources is not None else DEFAULT_SOURCES

    def _resolve_ids(self, case_number: str, device_uid: str) -> tuple[Optional[int], Optional[int]]:
        case_row = load_case(case_number)
        case_id = case_row["case_id"] if case_row else None
        device_id: Optional[int] = None
        if case_row:
            device_row = get_device_record(case_number, device_uid)
            device_id = device_row["device_id"] if device_row else None
        return case_id, device_id

    def build(self, case_number: str, device_uid: str) -> Dict[str, Any]:
        """Incrementally build (or extend) the timeline for one case/device.

        Safe to call repeatedly (e.g. after every acquisition, or on
        demand from a future Timeline Viewer) -- each source only
        processes what's new since its own last watermark, and every
        insert is deduplicated at the database level regardless.
        """
        case_id, device_id = self._resolve_ids(case_number, device_uid)
        per_source_results: Dict[str, Dict[str, int]] = {}
        total_new_events = 0

        for source in self.sources:
            watermark = self.source_repository.get_watermark(case_number, device_uid, source.name)
            cursor = watermark["last_cursor"] if watermark else None
            context = TimelineBuildContext(
                case_number=case_number,
                device_uid=device_uid,
                case_id=case_id,
                device_id=device_id,
                watermark_cursor=cursor,
                evidence_repository=self.evidence_repository,
                acquisition_repository=self.acquisition_repository,
            )
            events, new_cursor = source.generate(context)
            inserted = self.timeline_repository.bulk_insert_events([event.to_fields() for event in events])
            self.source_repository.update_watermark(
                case_number,
                device_uid,
                source.name,
                last_cursor=new_cursor,
                events_generated_delta=inserted,
            )
            per_source_results[source.name] = {"generated": len(events), "inserted": inserted}
            total_new_events += inserted

        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "new_events": total_new_events,
            "sources": per_source_results,
        }
