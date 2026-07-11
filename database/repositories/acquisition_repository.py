"""Repository for acquisition-run records (the ``acquisitions`` table).

Introduced in Phase 3.1 and wired into
:class:`core.acquisition.engine.AcquisitionEngine` in Phase 3.2:
``record_run`` is called when a run starts (or a ``running`` run is
resumed), ``update_status`` is called after every stage and again at
finalize, giving every acquisition a first-class, queryable database
record alongside the ``acquisition_summary.json`` file it also writes.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from database.mft_database import MFTDatabase, get_db

_UPDATABLE_COLUMNS = (
    "status",
    "completed_at",
    "files_acquired",
    "total_size",
    "verified_count",
    "mismatched_count",
    "missing_count",
)


class AcquisitionRepository:
    """CRUD for the ``acquisitions`` table."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self):
        return self.db._connect()

    def record_run(
        self,
        case_number: str,
        device_uid: str,
        profile: str,
        status: str = "running",
        case_id: Optional[int] = None,
        device_id: Optional[int] = None,
        started_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a new acquisition-run record and return it."""
        started_at = started_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn = self._connect()
        try:
            cursor = conn.execute(
                """
                INSERT INTO acquisitions (case_number, device_uid, case_id, device_id, profile, status, started_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (case_number, device_uid, case_id, device_id, profile, status, started_at),
            )
            conn.commit()
            acquisition_id = cursor.lastrowid
        finally:
            conn.close()
        return self.find_by_id(acquisition_id)

    def update_status(
        self,
        acquisition_id: int,
        status: str,
        completed_at: Optional[str] = None,
        files_acquired: Optional[int] = None,
        total_size: Optional[int] = None,
        verified_count: Optional[int] = None,
        mismatched_count: Optional[int] = None,
        missing_count: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """Update status/counters on an existing acquisition-run record."""
        fields: Dict[str, Any] = {"status": status}
        for column, value in (
            ("completed_at", completed_at),
            ("files_acquired", files_acquired),
            ("total_size", total_size),
            ("verified_count", verified_count),
            ("mismatched_count", mismatched_count),
            ("missing_count", missing_count),
        ):
            if value is not None:
                fields[column] = value

        columns = [column for column in _UPDATABLE_COLUMNS if column in fields]
        set_clause = ", ".join(f"{column} = ?" for column in columns)
        values = [fields[column] for column in columns] + [acquisition_id]

        conn = self._connect()
        try:
            conn.execute(f"UPDATE acquisitions SET {set_clause} WHERE acquisition_id = ?", values)
            conn.commit()
        finally:
            conn.close()
        return self.find_by_id(acquisition_id)

    def find_by_id(self, acquisition_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM acquisitions WHERE acquisition_id = ?", (acquisition_id,)
            ).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def list_by_case(self, case_number: str) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM acquisitions WHERE case_number = ? ORDER BY started_at DESC",
                (case_number,),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def latest_for_device(self, case_number: str, device_uid: str) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT * FROM acquisitions
                WHERE case_number = ? AND device_uid = ?
                ORDER BY started_at DESC LIMIT 1
                """,
                (case_number, device_uid),
            ).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()
