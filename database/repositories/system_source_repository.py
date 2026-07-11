"""Repository for the ``system_sources`` table (SystemRepository).

Mirrors :class:`~database.repositories.browser_profile_repository.BrowserProfileRepository`:
this is the parent record every artifact table links back to via ``source_id``.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from database.mft_database import MFTDatabase, get_db


class SystemRepository:
    """CRUD for the ``system_sources`` parent table."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self):
        return self.db._connect()

    def insert(self, fields: Dict[str, Any]) -> Dict[str, Any]:
        conn = self._connect()
        try:
            columns = ", ".join(fields.keys())
            placeholders = ", ".join("?" for _ in fields)
            cursor = conn.execute(
                f"INSERT INTO system_sources ({columns}) VALUES ({placeholders})",
                tuple(fields.values()),
            )
            conn.commit()
            return self.get_by_id(cursor.lastrowid)
        finally:
            conn.close()

    def get_by_id(self, source_id: int) -> Dict[str, Any]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM system_sources WHERE source_id = ?", (source_id,)).fetchone()
            return dict(row)
        finally:
            conn.close()

    def find_by_external_id(
        self, case_number: str, device_uid: str, source_key: str, external_source_id: str
    ) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT * FROM system_sources
                WHERE case_number = ? AND device_uid = ? AND source_key = ? AND external_source_id = ?
                """,
                (case_number, device_uid, source_key, external_source_id),
            ).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def update(self, source_id: int, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not updates:
            return self.get_by_id(source_id)
        conn = self._connect()
        try:
            assignments = ", ".join(f"{column} = ?" for column in updates)
            conn.execute(
                f"UPDATE system_sources SET {assignments} WHERE source_id = ?",
                (*updates.values(), source_id),
            )
            conn.commit()
            return self.get_by_id(source_id)
        finally:
            conn.close()

    def filter(
        self,
        *,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        source_key: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if case_number:
            clauses.append("case_number = ?")
            params.append(case_number)
        if device_uid:
            clauses.append("device_uid = ?")
            params.append(device_uid)
        if source_key:
            clauses.append("source_key = ?")
            params.append(source_key)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = self._connect()
        try:
            rows = conn.execute(f"SELECT * FROM system_sources {where} ORDER BY source_name", params).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()
