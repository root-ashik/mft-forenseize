"""Public facade for the Timeline Engine.

``TimelineEngine`` is the single entry point future consumers (a Timeline
Viewer, Reports, Messaging/Browser analysis, Recovery, or AI modules) are
expected to depend on -- mirroring how
:class:`core.evidence.manager.EvidenceManager` fronts the evidence
database. It owns building (via :class:`~core.timeline.builder.TimelineBuilder`),
searching, and bookmarking, and does not import or depend on anything
Qt/UI-related.
"""

from __future__ import annotations

from typing import Any, Dict, Iterator, List, Optional, Sequence

from core.timeline.builder import TimelineBuilder
from core.timeline.sources import TimelineSource
from database.repositories.evidence_repository import EvidenceRepository
from database.repositories.timeline_bookmark_repository import TimelineBookmarkRepository
from database.repositories.timeline_repository import TimelineRepository
from database.repositories.timeline_source_repository import TimelineSourceRepository

#: Batch size for ``iter_events`` -- large exports/reports page through the
#: repository this many rows at a time instead of ever holding a whole
#: case's timeline in memory at once.
_ITER_BATCH_SIZE = 500


class TimelineEngine:
    """Build, search, and bookmark the forensic timeline for a case."""

    def __init__(self, db_path: Optional[str] = None, sources: Optional[Sequence[TimelineSource]] = None) -> None:
        self.db_path = db_path
        self.repository = TimelineRepository(db_path)
        self.bookmark_repository = TimelineBookmarkRepository(db_path)
        self.source_repository = TimelineSourceRepository(db_path)
        self.builder = TimelineBuilder(db_path, sources=sources)
        self._evidence_repository = EvidenceRepository(db_path)

    def build_timeline(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        """Incrementally build the timeline for one device, or every device with evidence in the case.

        Never rescans the filesystem -- every source reads already
        acquired/registered database rows (see ``core.timeline.sources``).
        """
        if device_uid:
            return self.builder.build(case_number, device_uid)

        device_uids = self._evidence_repository.list_distinct_device_uids(case_number)
        runs = [self.builder.build(case_number, uid) for uid in device_uids]
        return {
            "case_number": case_number,
            "device_uid": None,
            "new_events": sum(run["new_events"] for run in runs),
            "runs": runs,
        }

    def search(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        **filters: Any,
    ) -> List[Dict[str, Any]]:
        """Search/filter/sort/page the timeline -- a thin pass-through to ``TimelineRepository.filter``."""
        return self.repository.filter(case_number=case_number, device_uid=device_uid, **filters)

    def count(self, case_number: Optional[str] = None, device_uid: Optional[str] = None, **filters: Any) -> int:
        return self.repository.count(case_number=case_number, device_uid=device_uid, **filters)

    def iter_events(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        batch_size: int = _ITER_BATCH_SIZE,
        **filters: Any,
    ) -> Iterator[Dict[str, Any]]:
        """Yield every matching event one at a time, paging through the repository in batches.

        For exports/reports over a potentially large investigation --
        never materializes more than ``batch_size`` rows at once. Orders
        by ``timeline_id`` (not the caller's sort) so paging is stable
        even if new events are inserted while iterating.
        """
        offset = 0
        while True:
            batch = self.repository.filter(
                case_number=case_number,
                device_uid=device_uid,
                order_by="timeline_id ASC",
                limit=batch_size,
                offset=offset,
                **filters,
            )
            if not batch:
                return
            yield from batch
            if len(batch) < batch_size:
                return
            offset += batch_size

    def get_last_built_at(self, case_number: str, device_uid: Optional[str] = None) -> Optional[str]:
        """Most recent build timestamp across every source for this case/device (header display only)."""
        return self.source_repository.get_latest_build_time(case_number, device_uid=device_uid)

    def bookmark_event(self, timeline_id: int, note: Optional[str] = None) -> Optional[Dict[str, Any]]:
        return self.bookmark_repository.bookmark(timeline_id, note=note)

    def unbookmark_event(self, timeline_id: int) -> None:
        self.bookmark_repository.unbookmark(timeline_id)

    def list_bookmarks(self, case_number: Optional[str] = None, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.bookmark_repository.list_bookmarked(case_number=case_number, device_uid=device_uid)
