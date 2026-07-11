"""Repository for the ``browser_profiles`` table."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from database.mft_database import MFTDatabase, get_db


class BrowserProfileRepository:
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
                f"INSERT INTO browser_profiles ({columns}) VALUES ({placeholders})",
                tuple(fields.values()),
            )
            conn.commit()
            return self.get_by_id(cursor.lastrowid)
        finally:
            conn.close()

    def get_by_id(self, profile_id: int) -> Dict[str, Any]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM browser_profiles WHERE profile_id = ?", (profile_id,)).fetchone()
            return dict(row)
        finally:
            conn.close()

    def find_by_external_id(
        self, case_number: str, device_uid: str, app_key: str, external_profile_id: str
    ) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT * FROM browser_profiles
                WHERE case_number = ? AND device_uid = ? AND app_key = ? AND external_profile_id = ?
                """,
                (case_number, device_uid, app_key, external_profile_id),
            ).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def update(self, profile_id: int, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not updates:
            return self.get_by_id(profile_id)
        conn = self._connect()
        try:
            assignments = ", ".join(f"{column} = ?" for column in updates)
            conn.execute(
                f"UPDATE browser_profiles SET {assignments} WHERE profile_id = ?",
                (*updates.values(), profile_id),
            )
            conn.commit()
            return self.get_by_id(profile_id)
        finally:
            conn.close()

    def filter(
        self,
        *,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        app_key: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if case_number:
            clauses.append("case_number = ?")
            params.append(case_number)
        if device_uid:
            clauses.append("device_uid = ?")
            params.append(device_uid)
        if app_key:
            clauses.append("app_key = ?")
            params.append(app_key)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = self._connect()
        try:
            rows = conn.execute(f"SELECT * FROM browser_profiles {where} ORDER BY profile_name", params).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()
