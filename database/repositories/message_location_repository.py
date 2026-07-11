"""Repository for the ``message_locations`` table (shared-location messages)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from database.mft_database import MFTDatabase, get_db

WRITABLE_LOCATION_COLUMNS = ("message_id", "latitude", "longitude", "address", "accuracy", "metadata_json")


class MessageLocationRepository:
    """CRUD/list for the ``message_locations`` table."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self):
        return self.db._connect()

    def insert(self, fields: Dict[str, Any]) -> Dict[str, Any]:
        if not fields.get("message_id"):
            raise ValueError("insert() requires 'message_id'")

        payload = dict(fields)
        payload.setdefault("created_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        columns = [column for column in WRITABLE_LOCATION_COLUMNS if column in payload] + ["created_at"]
        values = [payload[column] for column in columns]
        placeholders = ", ".join("?" for _ in columns)
        column_list = ", ".join(columns)

        conn = self._connect()
        try:
            cursor = conn.execute(
                f"INSERT INTO message_locations ({column_list}) VALUES ({placeholders})",
                values,
            )
            conn.commit()
            location_id = cursor.lastrowid
        finally:
            conn.close()
        return self.find_by_id(location_id)

    def find_by_id(self, location_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM message_locations WHERE location_id = ?", (location_id,)).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def list_by_conversation(self, conversation_id: int) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT ml.*, m.timestamp_utc AS message_timestamp_utc, m.external_message_id
                FROM message_locations ml
                JOIN messages m ON m.message_id = ml.message_id
                WHERE m.conversation_id = ?
                ORDER BY m.timestamp_utc ASC, ml.location_id ASC
                """,
                (conversation_id,),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def list_by_message(self, message_id: int) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM message_locations WHERE message_id = ? ORDER BY location_id", (message_id,)
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()
