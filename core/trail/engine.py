"""Public facade for the Android Forensic Trail Engine (Phase 7.5).

Builds on Timeline, Messaging, Browser, System, Evidence, and the
Investigation Engine. Never duplicates timeline events -- only groups
and correlates existing data into reconstructed activity trails.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from core.trail.analytics import TrailAnalytics
from core.trail.builder import TrailBuilder
from core.trail.correlation import TrailCorrelationEngine
from core.trail.models import ForensicTrail
from core.trail.search import TrailSearch
from database.repositories.trail_repository import TrailRepository


class AndroidForensicTrailEngine:
    """Reconstruct, search, and analyze cross-framework forensic activity trails."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = db_path
        self.repository = TrailRepository(db_path)
        self.builder = TrailBuilder(db_path)
        self.correlation = TrailCorrelationEngine(db_path)
        self.search = TrailSearch(db_path)
        self.analytics = TrailAnalytics(db_path)

    def build_trails(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        *,
        window_minutes: int = 5,
        min_events: int = 2,
    ) -> Dict[str, Any]:
        """Rebuild trails for one device, or every device in the case."""
        if device_uid:
            return self.builder.build_trails(
                case_number, device_uid, window_minutes=window_minutes, min_events=min_events
            )

        from database.repositories.evidence_repository import EvidenceRepository

        evidence_repo = EvidenceRepository(self.db_path)
        device_uids = evidence_repo.list_distinct_device_uids(case_number)
        runs = [
            self.builder.build_trails(case_number, uid, window_minutes=window_minutes, min_events=min_events)
            for uid in device_uids
        ]
        return {
            "case_number": case_number,
            "device_uid": None,
            "trails_created": sum(run["trails_created"] for run in runs),
            "trails_updated": sum(run["trails_updated"] for run in runs),
            "trails_total": sum(run["trails_total"] for run in runs),
            "runs": runs,
        }

    def get_trail(self, trail_id: int) -> Optional[ForensicTrail]:
        return self.builder.get_trail(trail_id)
