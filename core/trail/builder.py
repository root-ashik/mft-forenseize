"""Forensic trail reconstruction builder (Phase 7.5).

Reads timeline events (via the existing Timeline Engine -- never duplicates
events), clusters them into activity bursts, maps each event to a trail
step, enriches via :class:`~core.trail.correlation.TrailCorrelationEngine`,
scores confidence, and persists through :class:`~database.repositories.trail_repository.TrailRepository`.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.timeline.engine import TimelineEngine
from core.trail.correlation import TrailCorrelationEngine
from core.trail.models import ForensicTrail, TRAIL_TYPES, TrailStep
from database.repositories.evidence_repository import EvidenceRepository
from database.repositories.trail_repository import TrailRepository

_MIN_CLUSTER_EVENTS = 2

_EVENT_TO_STEP_TYPE: Dict[str, str] = {
    "message_sent": "message",
    "message_received": "message",
    "message_edited": "message",
    "message_forwarded": "forward",
    "message_deleted": "delete",
    "reaction_added": "reaction",
    "attachment_sent": "attachment",
    "location_shared": "location",
    "call_started": "call",
    "call_ended": "call",
    "search_performed": "search",
    "url_visited": "visit",
    "browser_redirect": "redirect",
    "download_started": "download",
    "download_completed": "download",
    "download_detected": "download",
    "download_interrupted": "download",
    "file_created": "created",
    "file_modified": "modified",
    "document_opened": "opened",
    "document_recent": "recent",
    "media_created": "capture",
    "media_modified": "modify",
    "application_installed": "install",
    "application_removed": "uninstall",
    "application_detected": "launch",
    "permission_granted": "grant_permission",
    "wifi_connected": "wifi_connected",
    "wifi_disconnected": "wifi_disconnected",
    "wifi_saved": "wifi_saved",
    "bluetooth_paired": "bluetooth_paired",
    "bluetooth_connected": "bluetooth_connected",
    "device_connected": "boot",
    "device_information": "unlock",
    "acquisition_completed": "shutdown",
    "evidence_acquired": "created",
    "account_added": "use",
    "sim_inserted": "use",
    "share": "share",
}

_EVENT_TO_TRAIL_TYPE: Dict[str, str] = {
    "message_sent": "communication",
    "message_received": "communication",
    "message_forwarded": "communication",
    "reaction_added": "communication",
    "attachment_sent": "communication",
    "location_shared": "communication",
    "call_started": "communication",
    "search_performed": "browser",
    "url_visited": "browser",
    "browser_redirect": "browser",
    "download_started": "download",
    "download_completed": "download",
    "download_detected": "download",
    "download_interrupted": "download",
    "file_created": "file",
    "file_modified": "file",
    "document_opened": "file",
    "document_recent": "file",
    "media_created": "media",
    "media_modified": "media",
    "application_installed": "installation",
    "application_removed": "application",
    "application_detected": "application",
    "permission_granted": "application",
    "wifi_connected": "network",
    "wifi_disconnected": "network",
    "wifi_saved": "network",
    "bluetooth_paired": "network",
    "bluetooth_connected": "network",
    "device_connected": "device",
    "device_information": "device",
    "acquisition_completed": "device",
    "evidence_acquired": "file",
    "account_added": "device",
    "sim_inserted": "device",
}


def _parse_timestamp(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    text = value.strip()
    for candidate in (text, text.replace("Z", "+00:00"), text.replace("T", " ")):
        try:
            return datetime.fromisoformat(candidate)
        except ValueError:
            continue
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _metadata_dict(raw: Optional[str]) -> Dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


class TrailBuilder:
    """Reconstruct forensic activity trails from existing framework data."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self._timeline = TimelineEngine(db_path)
        self._repository = TrailRepository(db_path)
        self._correlation = TrailCorrelationEngine(db_path)
        self._evidence = EvidenceRepository(db_path)

    def build_trails(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        *,
        window_minutes: int = 5,
        min_events: int = _MIN_CLUSTER_EVENTS,
    ) -> Dict[str, Any]:
        """Cluster timeline events, reconstruct trails, persist, and return build stats."""
        events = self._timeline.search(
            case_number=case_number,
            device_uid=device_uid,
            order_by="event_timestamp_utc ASC",
        )
        clusters = self._cluster_events(events, window_minutes=window_minutes, min_events=min_events)
        duplicate_hashes = self._duplicate_evidence_hashes(case_number, device_uid)

        created = 0
        updated = 0
        trails_built: List[ForensicTrail] = []

        self._correlation.begin_batch(case_number, device_uid)
        try:
            for cluster_events in clusters:
                trail = self._build_trail_from_cluster(
                    cluster_events, case_number, device_uid, duplicate_hashes=duplicate_hashes
                )
                if trail is None:
                    continue
                resolved_device = device_uid or cluster_events[0].get("device_uid", "")
                trail = self._correlation.enrich_trail(trail, case_number, resolved_device)
                row, was_created = self._repository.upsert_trail(
                    trail.to_trail_fields(case_number, resolved_device)
                )
                trail.trail_id = row["trail_id"]
                self._repository.replace_trail_steps(trail.trail_id, [step.to_fields() for step in trail.steps])
                self._repository.replace_trail_links(
                    trail.trail_id, [link.to_fields() for link in trail.artifact_links]
                )
                trails_built.append(trail)
                if was_created:
                    created += 1
                else:
                    updated += 1
        finally:
            self._correlation.end_batch()

        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "clusters_processed": len(clusters),
            "trails_created": created,
            "trails_updated": updated,
            "trails_total": len(trails_built),
        }

    def get_trail(self, trail_id: int) -> Optional[ForensicTrail]:
        row = self._repository.get_trail(trail_id)
        if row is None:
            return None
        steps = [
            TrailStep(
                step_type=step["step_type"],
                step_time=step.get("step_time"),
                title=step.get("title") or "",
                description=step.get("description"),
                source_domain=step.get("source_domain"),
                evidence_id=step.get("evidence_id"),
                timeline_id=step.get("timeline_id"),
                artifact_ref=step.get("artifact_ref"),
                metadata=_metadata_dict(step.get("metadata_json")),
            )
            for step in self._repository.list_steps(trail_id)
        ]
        related_apps: List[str] = []
        if row.get("related_applications"):
            try:
                related_apps = json.loads(row["related_applications"])
            except (TypeError, ValueError):
                related_apps = []
        return ForensicTrail(
            trail_id=row["trail_id"],
            trail_type=row["trail_type"],
            external_trail_id=row["external_trail_id"],
            start_time=row.get("start_time"),
            end_time=row.get("end_time"),
            primary_application=row.get("primary_application"),
            related_applications=related_apps,
            confidence_score=float(row.get("confidence_score") or 0.0),
            evidence_count=int(row.get("evidence_count") or 0),
            steps=steps,
            metadata=_metadata_dict(row.get("metadata_json")),
        )

    def _cluster_events(
        self, events: Sequence[Dict[str, Any]], *, window_minutes: int, min_events: int
    ) -> List[List[Dict[str, Any]]]:
        timestamped: List[Tuple[datetime, Dict[str, Any]]] = []
        for event in events:
            when = _parse_timestamp(event.get("event_timestamp_utc"))
            if when is not None:
                timestamped.append((when, event))
        window = timedelta(minutes=window_minutes)
        clusters: List[List[Dict[str, Any]]] = []
        current: List[Dict[str, Any]] = []
        last_time: Optional[datetime] = None
        for when, event in timestamped:
            if current and last_time is not None and (when - last_time) > window:
                if len(current) >= min_events:
                    clusters.append(current)
                current = []
            current.append(event)
            last_time = when
        if len(current) >= min_events:
            clusters.append(current)
        return clusters

    def _build_trail_from_cluster(
        self,
        events: List[Dict[str, Any]],
        case_number: str,
        device_uid: Optional[str],
        *,
        duplicate_hashes: Set[str],
    ) -> Optional[ForensicTrail]:
        ordered = sorted(events, key=lambda event: event.get("event_timestamp_utc") or "")
        steps: List[TrailStep] = []
        evidence_ids: List[int] = []
        timeline_ids: List[int] = []
        domains: set = set()
        applications: Counter = Counter()

        for event in ordered:
            event_type = event.get("event_type") or ""
            source = event.get("source") or "timeline"
            domains.add(source)
            metadata = _metadata_dict(event.get("metadata_json"))
            app_key = metadata.get("app_key") or event.get("collector_name") or source
            if app_key:
                applications[app_key] += 1
            evidence_id = event.get("evidence_id")
            timeline_id = event.get("timeline_id")
            if evidence_id:
                evidence_ids.append(evidence_id)
            if timeline_id:
                timeline_ids.append(timeline_id)
            step_type = _EVENT_TO_STEP_TYPE.get(event_type, event_type or "event")
            if event_type == "message_sent" and metadata.get("reply_to_message_id"):
                step_type = "reply"
            steps.append(
                TrailStep(
                    step_type=step_type,
                    step_time=event.get("event_timestamp_utc"),
                    title=event.get("title") or event_type,
                    description=event.get("description"),
                    source_domain=source,
                    evidence_id=evidence_id,
                    timeline_id=timeline_id,
                    artifact_ref=json.dumps({"event_type": event_type, "source": source}),
                    metadata=metadata,
                )
            )

        trail_type = self._classify_trail_type(ordered)
        primary_application = applications.most_common(1)[0][0] if applications else None
        related_applications = [app for app, _ in applications.most_common() if app != primary_application]
        start_time = ordered[0].get("event_timestamp_utc")
        end_time = ordered[-1].get("event_timestamp_utc")
        external_trail_id = self._external_trail_id(trail_type, start_time, end_time, timeline_ids)
        confidence = self._confidence_score(
            steps=steps,
            domains=domains,
            start_time=start_time,
            end_time=end_time,
            evidence_ids=evidence_ids,
            duplicate_hashes=duplicate_hashes,
        )

        return ForensicTrail(
            trail_type=trail_type,
            external_trail_id=external_trail_id,
            start_time=start_time,
            end_time=end_time,
            primary_application=primary_application,
            related_applications=related_applications,
            confidence_score=confidence,
            evidence_count=len(set(evidence_ids)),
            steps=steps,
            evidence_ids=sorted(set(evidence_ids)),
            timeline_ids=sorted(set(timeline_ids)),
            metadata={
                "domains": sorted(domains),
                "step_count": len(steps),
                "supporting_artifact_count": len(steps) + len(set(evidence_ids)),
            },
        )

    def _classify_trail_type(self, events: Sequence[Dict[str, Any]]) -> str:
        type_counts: Counter = Counter()
        sources: set = set()
        event_types: set = set()
        for event in events:
            sources.add(event.get("source"))
            event_type = event.get("event_type") or ""
            event_types.add(event_type)
            type_counts[_EVENT_TO_TRAIL_TYPE.get(event_type, "device")] += 1

        if {"wifi_connected", "wifi_saved"} & event_types and (
            "browser" in sources or "messaging" in sources or {"download_detected", "download_completed"} & event_types
        ):
            return "network"
        if "application_installed" in event_types:
            return "installation"
        if type_counts:
            return type_counts.most_common(1)[0][0]
        return "device"

    @staticmethod
    def _external_trail_id(
        trail_type: str, start_time: Optional[str], end_time: Optional[str], timeline_ids: Sequence[int]
    ) -> str:
        digest = hashlib.sha256(",".join(str(tid) for tid in sorted(timeline_ids)).encode()).hexdigest()[:16]
        return f"{trail_type}:{start_time}:{end_time}:{digest}"

    def _confidence_score(
        self,
        *,
        steps: Sequence[TrailStep],
        domains: set,
        start_time: Optional[str],
        end_time: Optional[str],
        evidence_ids: Sequence[int],
        duplicate_hashes: Set[str],
    ) -> float:
        artifact_score = min(0.4, len(steps) * 0.05)
        cross_framework = min(0.25, max(0, len(domains) - 1) * 0.08)
        start_dt = _parse_timestamp(start_time)
        end_dt = _parse_timestamp(end_time)
        time_consistency = 0.15
        if start_dt and end_dt and end_dt < start_dt:
            time_consistency = 0.0

        duplicate_penalty = 0.0
        missing_penalty = 0.0
        for evidence_id in set(evidence_ids):
            row = self._evidence.find_by_id(evidence_id)
            if row is None:
                missing_penalty += 0.05
            elif row.get("sha256") in duplicate_hashes:
                duplicate_penalty += 0.03

        duplicate_penalty = min(0.15, duplicate_penalty)
        missing_penalty = min(0.2, missing_penalty)
        score = artifact_score + cross_framework + time_consistency + 0.2 - duplicate_penalty - missing_penalty
        return round(max(0.0, min(1.0, score)), 3)

    def _duplicate_evidence_hashes(self, case_number: str, device_uid: Optional[str]) -> Set[str]:
        rows = self._evidence.filter(case_number=case_number, device_uid=device_uid, limit=None)
        counts: Counter = Counter(row.get("sha256") for row in rows if row.get("sha256"))
        return {sha for sha, count in counts.items() if count > 1}
