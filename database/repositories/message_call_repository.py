"""Repository for the ``message_calls`` table (VoIP/voice-call log entries)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from database.mft_database import MFTDatabase, get_db

WRITABLE_CALL_COLUMNS = (
    "message_id",
    "conversation_id",
    "call_type",
    "call_direction",
    "duration_seconds",
    "started_time",
    "ended_time",
    "participant_id",
    "metadata_json",
)


class MessageCallRepository:
    """CRUD/list for the ``message_calls`` table."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self):
        return self.db._connect()

    def insert(self, fields: Dict[str, Any]) -> Dict[str, Any]:
        if not fields.get("conversation_id"):
            raise ValueError("insert() requires 'conversation_id'")

        payload = dict(fields)
        payload.setdefault("created_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        columns = [column for column in WRITABLE_CALL_COLUMNS if column in payload] + ["created_at"]
        values = [payload[column] for column in columns]
        placeholders = ", ".join("?" for _ in columns)
        column_list = ", ".join(columns)

        conn = self._connect()
        try:
            cursor = conn.execute(
                f"INSERT INTO message_calls ({column_list}) VALUES ({placeholders})",
                values,
            )
            conn.commit()
            call_id = cursor.lastrowid
        finally:
            conn.close()
        return self.find_by_id(call_id)

    def find_by_id(self, call_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM message_calls WHERE call_id = ?", (call_id,)).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def list_by_conversation(self, conversation_id: int) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM message_calls WHERE conversation_id = ? ORDER BY call_id", (conversation_id,)
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()
