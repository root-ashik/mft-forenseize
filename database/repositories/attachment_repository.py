"""Repository for the ``attachments`` table.

An attachment always has an ``evidence_id`` once
:class:`core.messaging.attachment_manager.AttachmentManager` has matched it
to an already-acquired file -- the attachment row never duplicates the
evidence table's hash/size metadata beyond what is useful for quick
messaging-scoped lookups (hash, filename, mime type).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from database.mft_database import MFTDatabase, get_db

WRITABLE_ATTACHMENT_COLUMNS = (
    "message_id",
    "evidence_id",
    "filename",
    "mime_type",
    "size",
    "hash",
    "thumbnail",
    "metadata_json",
)


class AttachmentRepository:
    """CRUD/find/list for the ``attachments`` table."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self):
        return self.db._connect()

    def insert(self, fields: Dict[str, Any]) -> Dict[str, Any]:
        payload = dict(fields)
        payload.setdefault("created_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        columns = [column for column in WRITABLE_ATTACHMENT_COLUMNS if column in payload] + ["created_at"]
        values = [payload[column] for column in columns]
        placeholders = ", ".join("?" for _ in columns)
        column_list = ", ".join(columns)

        conn = self._connect()
        try:
            cursor = conn.execute(
                f"INSERT INTO attachments ({column_list}) VALUES ({placeholders})",
                values,
            )
            conn.commit()
            attachment_id = cursor.lastrowid
        finally:
            conn.close()
        return self.find_by_id(attachment_id)

    def update(self, attachment_id: int, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        columns = [column for column in WRITABLE_ATTACHMENT_COLUMNS if column in fields]
        if not columns:
            return self.find_by_id(attachment_id)
        set_clause = ", ".join(f"{column} = ?" for column in columns)
        values = [fields[column] for column in columns] + [attachment_id]

        conn = self._connect()
        try:
            conn.execute(f"UPDATE attachments SET {set_clause} WHERE attachment_id = ?", values)
            conn.commit()
        finally:
            conn.close()
        return self.find_by_id(attachment_id)

    def find_by_id(self, attachment_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM attachments WHERE attachment_id = ?", (attachment_id,)).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def find_by_evidence_id(self, evidence_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM attachments WHERE evidence_id = ?", (evidence_id,)).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def list_by_message(self, message_id: int) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM attachments WHERE message_id = ? ORDER BY attachment_id", (message_id,)
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def list_by_conversation(self, conversation_id: int) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT a.*, m.timestamp_utc AS message_timestamp_utc, m.external_message_id
                FROM attachments a
                JOIN messages m ON m.message_id = a.message_id
                WHERE m.conversation_id = ?
                ORDER BY m.timestamp_utc ASC, a.attachment_id ASC
                """,
                (conversation_id,),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def search_by_filename(
        self,
        case_number: str,
        query: str,
        device_uid: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        clauses = ["c.case_number = ?", "a.filename LIKE ?"]
        params: List[Any] = [case_number, f"%{query}%"]
        if device_uid:
            clauses.append("c.device_uid = ?")
            params.append(device_uid)
        where_sql = " AND ".join(clauses)
        sql = f"""
            SELECT a.*, m.conversation_id, m.timestamp_utc AS message_timestamp_utc
            FROM attachments a
            JOIN messages m ON m.message_id = a.message_id
            JOIN conversations c ON c.conversation_id = m.conversation_id
            WHERE {where_sql}
            ORDER BY m.timestamp_utc DESC
        """
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)

        conn = self._connect()
        try:
            rows = conn.execute(sql, params).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def list_by_hash(self, file_hash: str) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM attachments WHERE hash = ?", (file_hash,)).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()
