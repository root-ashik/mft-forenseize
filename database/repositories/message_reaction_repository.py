"""Repository for the ``message_reactions`` table (emoji/text reactions to a message)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from database.mft_database import MFTDatabase, get_db

WRITABLE_REACTION_COLUMNS = ("message_id", "participant_id", "reaction", "reacted_time", "metadata_json")


class MessageReactionRepository:
    """CRUD/list for the ``message_reactions`` table."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self):
        return self.db._connect()

    def insert(self, fields: Dict[str, Any]) -> Dict[str, Any]:
        if not fields.get("message_id") or not fields.get("reaction"):
            raise ValueError("insert() requires 'message_id' and 'reaction'")

        payload = dict(fields)
        payload.setdefault("created_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        columns = [column for column in WRITABLE_REACTION_COLUMNS if column in payload] + ["created_at"]
        values = [payload[column] for column in columns]
        placeholders = ", ".join("?" for _ in columns)
        column_list = ", ".join(columns)

        conn = self._connect()
        try:
            cursor = conn.execute(
                f"INSERT INTO message_reactions ({column_list}) VALUES ({placeholders})",
                values,
            )
            conn.commit()
            reaction_id = cursor.lastrowid
        finally:
            conn.close()
        return self.find_by_id(reaction_id)

    def find_by_id(self, reaction_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM message_reactions WHERE reaction_id = ?", (reaction_id,)).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def list_by_message(self, message_id: int) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM message_reactions WHERE message_id = ? ORDER BY reaction_id", (message_id,)
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()
