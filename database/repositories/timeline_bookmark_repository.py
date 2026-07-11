"""Repository for timeline-event bookmarking (a separate ``timeline_bookmarks`` table).

Unlike ``evidence.bookmark_flag`` (a plain column), timeline bookmarks get
their own table so an investigator can attach an optional note to the
bookmark itself -- the same one-to-one shape as marking a specific moment
in the timeline as noteworthy, without adding more nullable columns to
``timeline_events``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from database.mft_database import MFTDatabase, get_db
from database.repositories.timeline_repository import TimelineRepository


class TimelineBookmarkRepository:
    """CRUD for the ``timeline_bookmarks`` table."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()
        self.timeline_repository = TimelineRepository(db_path)

    def _connect(self):
        return self.db._connect()

    def bookmark(self, timeline_id: int, note: Optional[str] = None) -> Dict[str, Any]:
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO timeline_bookmarks (timeline_id, note, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(timeline_id) DO UPDATE SET note = excluded.note
                """,
                (timeline_id, note, created_at),
            )
            conn.commit()
        finally:
            conn.close()
        return self.timeline_repository.find_by_id(timeline_id)

    def unbookmark(self, timeline_id: int) -> None:
        conn = self._connect()
        try:
            conn.execute("DELETE FROM timeline_bookmarks WHERE timeline_id = ?", (timeline_id,))
            conn.commit()
        finally:
            conn.close()

    def is_bookmarked(self, timeline_id: int) -> bool:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT 1 FROM timeline_bookmarks WHERE timeline_id = ?", (timeline_id,)
            ).fetchone()
            return row is not None
        finally:
            conn.close()

    def list_bookmarked(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        return self.timeline_repository.filter(case_number=case_number, device_uid=device_uid, bookmarked=True)
