"""Repository for the ``participants`` table.

A participant is scoped to one conversation (see
``FORENSIC_ARCHITECTURE.md`` §4.3) -- the same real person appearing in
two different conversations gets two participant rows, deliberately kept
separate from :class:`~database.repositories.conversation_repository.ConversationMemberRepository`'s
group-roster join/leave tracking.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from database.mft_database import MFTDatabase, get_db

WRITABLE_PARTICIPANT_COLUMNS = (
    "conversation_id",
    "display_name",
    "phone",
    "username",
    "profile_identifier",
    "metadata_json",
)


class ParticipantRepository:
    """CRUD/find-or-create for the ``participants`` table."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self):
        return self.db._connect()

    def insert(self, fields: Dict[str, Any]) -> Dict[str, Any]:
        if not fields.get("conversation_id"):
            raise ValueError("insert() requires 'conversation_id'")

        payload = dict(fields)
        payload.setdefault("created_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        columns = [column for column in WRITABLE_PARTICIPANT_COLUMNS if column in payload] + ["created_at"]
        values = [payload[column] for column in columns]
        placeholders = ", ".join("?" for _ in columns)
        column_list = ", ".join(columns)

        conn = self._connect()
        try:
            cursor = conn.execute(
                f"INSERT INTO participants ({column_list}) VALUES ({placeholders})",
                values,
            )
            conn.commit()
            participant_id = cursor.lastrowid
        finally:
            conn.close()
        return self.find_by_id(participant_id)

    def find_by_id(self, participant_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM participants WHERE participant_id = ?", (participant_id,)).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def find_by_profile_identifier(
        self, conversation_id: int, profile_identifier: Optional[str]
    ) -> Optional[Dict[str, Any]]:
        """Look up an existing participant by its natural key -- the basis for find-or-create dedup."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM participants WHERE conversation_id = ? AND profile_identifier IS ?",
                (conversation_id, profile_identifier),
            ).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def update(self, participant_id: int, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        columns = [column for column in WRITABLE_PARTICIPANT_COLUMNS if column in fields]
        if not columns:
            return self.find_by_id(participant_id)
        set_clause = ", ".join(f"{column} = ?" for column in columns)
        values = [fields[column] for column in columns] + [participant_id]

        conn = self._connect()
        try:
            conn.execute(f"UPDATE participants SET {set_clause} WHERE participant_id = ?", values)
            conn.commit()
        finally:
            conn.close()
        return self.find_by_id(participant_id)

    def list_by_conversation(self, conversation_id: int) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM participants WHERE conversation_id = ? ORDER BY participant_id",
                (conversation_id,),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def search(self, case_number: str, query: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        """Case-insensitive substring search across name/phone/username, scoped to a case (via a join)."""
        clauses = ["c.case_number = ?", "(p.display_name LIKE ? OR p.phone LIKE ? OR p.username LIKE ?)"]
        like_term = f"%{query}%"
        params: List[Any] = [case_number, like_term, like_term, like_term]
        if device_uid:
            clauses.append("c.device_uid = ?")
            params.append(device_uid)
        where_sql = " AND ".join(clauses)

        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT p.* FROM participants p
                JOIN conversations c ON c.conversation_id = p.conversation_id
                WHERE {where_sql}
                ORDER BY p.participant_id
                """,
                params,
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()
