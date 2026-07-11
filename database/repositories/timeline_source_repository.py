"""Repository for the ``timeline_sources`` incremental-build ledger.

Each registered :class:`core.timeline.sources.TimelineSource` (e.g. one
generating events from evidence rows, another from acquisition runs) gets
its own watermark row per ``(case_number, device_uid, source_name)``. The
watermark (``last_cursor``) is an opaque string a source defines the
meaning of -- e.g. the highest ``evidence.id`` already processed, the
highest ``acquisitions.acquisition_id`` already processed, or the literal
string ``"done"`` for a source that only ever emits a fixed, one-time set
of events. This is what lets
:class:`core.timeline.builder.TimelineBuilder` rebuild a timeline
incrementally (Phase 4.1) instead of re-scanning and re-emitting
everything on every call.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from database.mft_database import MFTDatabase, get_db


class TimelineSourceRepository:
    """CRUD for the ``timeline_sources`` watermark table."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self):
        return self.db._connect()

    def get_watermark(self, case_number: str, device_uid: str, source_name: str) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM timeline_sources WHERE case_number = ? AND device_uid = ? AND source_name = ?",
                (case_number, device_uid, source_name),
            ).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def update_watermark(
        self,
        case_number: str,
        device_uid: str,
        source_name: str,
        last_cursor: Optional[str] = None,
        events_generated_delta: int = 0,
    ) -> Dict[str, Any]:
        """Persist a source's new cursor and add ``events_generated_delta`` to its running total.

        Idempotent upsert (``ON CONFLICT ... DO UPDATE``) keyed on the
        ``UNIQUE (case_number, device_uid, source_name)`` constraint, so a
        source's very first build creates the row and every subsequent
        build simply advances it.
        """
        last_built_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO timeline_sources (case_number, device_uid, source_name, last_cursor, last_built_at, events_generated)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(case_number, device_uid, source_name) DO UPDATE SET
                    last_cursor = excluded.last_cursor,
                    last_built_at = excluded.last_built_at,
                    events_generated = events_generated + excluded.events_generated
                """,
                (case_number, device_uid, source_name, last_cursor, last_built_at, events_generated_delta),
            )
            conn.commit()
        finally:
            conn.close()
        return self.get_watermark(case_number, device_uid, source_name)

    def list_for_case(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        """All watermark rows for a case (optionally scoped to one device)."""
        conn = self._connect()
        try:
            if device_uid:
                rows = conn.execute(
                    "SELECT * FROM timeline_sources WHERE case_number = ? AND device_uid = ?",
                    (case_number, device_uid),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM timeline_sources WHERE case_number = ?", (case_number,)).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def get_latest_build_time(self, case_number: str, device_uid: Optional[str] = None) -> Optional[str]:
        """The most recent ``last_built_at`` across every source for this case/device.

        Used by the Timeline Viewer's "Timeline Generated" header field --
        it is just a bookkeeping read, never used to decide what to build.
        """
        conn = self._connect()
        try:
            if device_uid:
                row = conn.execute(
                    "SELECT MAX(last_built_at) AS latest FROM timeline_sources WHERE case_number = ? AND device_uid = ?",
                    (case_number, device_uid),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT MAX(last_built_at) AS latest FROM timeline_sources WHERE case_number = ?", (case_number,)
                ).fetchone()
            return row["latest"] if row else None
        finally:
            conn.close()
