"""Repository for the ``messages`` table -- the core of the messaging framework.

Every column mirrors the generic message model from
``FORENSIC_ARCHITECTURE.md`` §4.3 (Phase 5.1): no ``whatsapp_messages``/
``telegram_messages`` special-casing, only ``app_key`` as data. Search and
filtering here back :class:`core.messaging.search.MessagingSearch` and the
future Conversation Viewer, following the same
search+filter+sort+pagination pattern already used by
:class:`~database.repositories.evidence_repository.EvidenceRepository` and
:class:`~database.repositories.timeline_repository.TimelineRepository`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from database.mft_database import MFTDatabase, get_db, resolve_db_path

WRITABLE_MESSAGE_COLUMNS = (
    "case_number",
    "device_uid",
    "conversation_id",
    "app_key",
    "external_message_id",
    "sender_participant_id",
    "receiver_participant_id",
    "timestamp_utc",
    "message_type",
    "body",
    "reply_to_message_id",
    "forwarded_flag",
    "edited_flag",
    "deleted_flag",
    "recovered_flag",
    "attachment_id",
    "evidence_id",
    "metadata_json",
)

_SORTABLE_MESSAGE_COLUMNS = ("message_id", "timestamp_utc", "message_type")
_DEFAULT_MESSAGE_ORDER_BY = "timestamp_utc DESC"


class MessageRepository:
    """CRUD, search, filter, sort, and pagination query methods for the ``messages`` table."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        normalized = resolve_db_path(db_path)
        self.db = MFTDatabase(normalized) if normalized else get_db()

    def _connect(self):
        return self.db._connect()

    @staticmethod
    def _as_bool_int(value: Any) -> int:
        return 1 if value else 0

    @staticmethod
    def _safe_order_by(order_by: str) -> str:
        parts = (order_by or "").strip().split()
        column = parts[0] if parts else ""
        direction = parts[1].upper() if len(parts) > 1 else "DESC"
        if column not in _SORTABLE_MESSAGE_COLUMNS:
            return _DEFAULT_MESSAGE_ORDER_BY
        if direction not in ("ASC", "DESC"):
            direction = "DESC"
        return f"{column} {direction}"

    # -- write path -----------------------------------------------------

    def insert(self, fields: Dict[str, Any]) -> Dict[str, Any]:
        required = ("case_number", "device_uid", "conversation_id", "app_key", "timestamp_utc")
        if any(not fields.get(key) for key in required):
            raise ValueError(f"insert() requires {required}")

        payload = dict(fields)
        for flag in ("forwarded_flag", "edited_flag", "deleted_flag", "recovered_flag"):
            if flag in payload:
                payload[flag] = self._as_bool_int(payload[flag])
        payload.setdefault("created_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

        columns = [column for column in WRITABLE_MESSAGE_COLUMNS if column in payload] + ["created_at"]
        values = [payload[column] for column in columns]
        placeholders = ", ".join("?" for _ in columns)
        column_list = ", ".join(columns)

        conn = self._connect()
        try:
            cursor = conn.execute(
                f"INSERT INTO messages ({column_list}) VALUES ({placeholders})",
                values,
            )
            conn.commit()
            message_id = cursor.lastrowid
        finally:
            conn.close()
        return self.find_by_id(message_id)

    def update(self, message_id: int, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        columns = [column for column in WRITABLE_MESSAGE_COLUMNS if column in fields]
        if not columns:
            return self.find_by_id(message_id)
        payload = dict(fields)
        for flag in ("forwarded_flag", "edited_flag", "deleted_flag", "recovered_flag"):
            if flag in payload:
                payload[flag] = self._as_bool_int(payload[flag])
        set_clause = ", ".join(f"{column} = ?" for column in columns)
        values = [payload[column] for column in columns] + [message_id]

        conn = self._connect()
        try:
            conn.execute(f"UPDATE messages SET {set_clause} WHERE message_id = ?", values)
            conn.commit()
        finally:
            conn.close()
        return self.find_by_id(message_id)

    # -- read path --------------------------------------------------------

    def find_by_id(self, message_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM messages WHERE message_id = ?", (message_id,)).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def find_by_external_id(
        self, conversation_id: int, external_message_id: Optional[str]
    ) -> Optional[Dict[str, Any]]:
        """Look up an existing message by its natural key -- the basis for parser re-run dedup."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM messages WHERE conversation_id = ? AND external_message_id IS ?",
                (conversation_id, external_message_id),
            ).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def external_id_map(self, conversation_id: int) -> Dict[str, int]:
        """Return ``external_message_id -> message_id`` for one conversation."""
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT external_message_id, message_id FROM messages WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchall()
            return {str(row[0]): int(row[1]) for row in rows if row[0]}
        finally:
            conn.close()

    def insert_many(self, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Insert many messages in one transaction using batched executemany."""
        if not rows:
            return []

        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        payloads: List[Dict[str, Any]] = []
        for fields in rows:
            required = ("case_number", "device_uid", "conversation_id", "app_key", "timestamp_utc")
            if any(not fields.get(key) for key in required):
                raise ValueError(f"insert_many() requires {required}")
            payload = dict(fields)
            for flag in ("forwarded_flag", "edited_flag", "deleted_flag", "recovered_flag"):
                if flag in payload:
                    payload[flag] = self._as_bool_int(payload[flag])
            payload.setdefault("created_at", created_at)
            payloads.append(payload)

        columns = [column for column in WRITABLE_MESSAGE_COLUMNS if any(column in row for row in payloads)]
        columns.append("created_at")
        column_list = ", ".join(columns)
        placeholders = ", ".join("?" for _ in columns)

        inserted: List[Dict[str, Any]] = []
        conn = self._connect()
        try:
            max_before = int(conn.execute("SELECT COALESCE(MAX(message_id), 0) FROM messages").fetchone()[0])
            values_batch = [[row.get(column) for column in columns] for row in payloads]
            conn.executemany(
                f"INSERT INTO messages ({column_list}) VALUES ({placeholders})",
                values_batch,
            )
            conn.commit()
            new_rows = conn.execute(
                """
                SELECT *
                FROM messages
                WHERE message_id > ?
                ORDER BY message_id ASC
                """,
                (max_before,),
            ).fetchall()
            for row in new_rows:
                inserted.append(dict(row))
        finally:
            conn.close()
        return inserted

    def update_reply_to_ids(self, updates: List[Tuple[int, int]]) -> None:
        """Batch-update reply_to_message_id for many messages."""
        if not updates:
            return
        conn = self._connect()
        try:
            conn.executemany(
                "UPDATE messages SET reply_to_message_id = ? WHERE message_id = ?",
                updates,
            )
            conn.commit()
        finally:
            conn.close()

    def list_by_conversation(
        self, conversation_id: int, limit: Optional[int] = None, offset: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        return self.filter(conversation_id=conversation_id, limit=limit, offset=offset, order_by="timestamp_utc ASC")

    def _build_where(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        conversation_id: Optional[int] = None,
        app_key: Optional[str] = None,
        sender_participant_id: Optional[int] = None,
        receiver_participant_id: Optional[int] = None,
        message_type: Optional[str] = None,
        has_attachment: Optional[bool] = None,
        evidence_id: Optional[int] = None,
        deleted_flag: Optional[bool] = None,
        forwarded_flag: Optional[bool] = None,
        has_reply: Optional[bool] = None,
        min_id: Optional[int] = None,
        query: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        exclude_message_types: Optional[List[str]] = None,
    ) -> Tuple[List[str], List[Any]]:
        equality_filters: Dict[str, Any] = {
            "case_number": case_number,
            "device_uid": device_uid,
            "conversation_id": conversation_id,
            "app_key": app_key,
            "sender_participant_id": sender_participant_id,
            "receiver_participant_id": receiver_participant_id,
            "message_type": message_type,
            "evidence_id": evidence_id,
        }
        clauses: List[str] = []
        params: List[Any] = []
        for column, value in equality_filters.items():
            if value is not None:
                clauses.append(f"{column} = ?")
                params.append(value)

        if deleted_flag is not None:
            clauses.append("deleted_flag = ?")
            params.append(self._as_bool_int(deleted_flag))

        if forwarded_flag is not None:
            clauses.append("forwarded_flag = ?")
            params.append(self._as_bool_int(forwarded_flag))

        if has_reply is not None:
            if has_reply:
                clauses.append("reply_to_message_id IS NOT NULL")
            else:
                clauses.append("reply_to_message_id IS NULL")

        if has_attachment is not None:
            if has_attachment:
                clauses.append("attachment_id IS NOT NULL")
            else:
                clauses.append("attachment_id IS NULL")

        if min_id is not None:
            clauses.append("message_id > ?")
            params.append(min_id)

        if date_from is not None:
            clauses.append("timestamp_utc >= ?")
            params.append(date_from)
        if date_to is not None:
            clauses.append("timestamp_utc <= ?")
            params.append(date_to)

        if query:
            clauses.append("body LIKE ?")
            params.append(f"%{query}%")

        if exclude_message_types:
            placeholders = ", ".join("?" for _ in exclude_message_types)
            clauses.append(f"message_type NOT IN ({placeholders})")
            params.extend(exclude_message_types)

        return clauses, params

    def filter(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        conversation_id: Optional[int] = None,
        app_key: Optional[str] = None,
        sender_participant_id: Optional[int] = None,
        receiver_participant_id: Optional[int] = None,
        message_type: Optional[str] = None,
        has_attachment: Optional[bool] = None,
        evidence_id: Optional[int] = None,
        deleted_flag: Optional[bool] = None,
        forwarded_flag: Optional[bool] = None,
        has_reply: Optional[bool] = None,
        min_id: Optional[int] = None,
        query: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        exclude_message_types: Optional[List[str]] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        order_by: str = _DEFAULT_MESSAGE_ORDER_BY,
    ) -> List[Dict[str, Any]]:
        """Flexible, AND-combined search + filter + sort + page over the messages table."""
        clauses, params = self._build_where(
            case_number=case_number,
            device_uid=device_uid,
            conversation_id=conversation_id,
            app_key=app_key,
            sender_participant_id=sender_participant_id,
            receiver_participant_id=receiver_participant_id,
            message_type=message_type,
            has_attachment=has_attachment,
            evidence_id=evidence_id,
            deleted_flag=deleted_flag,
            forwarded_flag=forwarded_flag,
            has_reply=has_reply,
            min_id=min_id,
            query=query,
            date_from=date_from,
            date_to=date_to,
            exclude_message_types=exclude_message_types,
        )
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM messages {where_sql} ORDER BY {self._safe_order_by(order_by)}".strip()
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
            if offset is not None:
                sql += " OFFSET ?"
                params.append(offset)

        conn = self._connect()
        try:
            rows = conn.execute(sql, params).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def count(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        conversation_id: Optional[int] = None,
        app_key: Optional[str] = None,
        sender_participant_id: Optional[int] = None,
        receiver_participant_id: Optional[int] = None,
        message_type: Optional[str] = None,
        has_attachment: Optional[bool] = None,
        evidence_id: Optional[int] = None,
        deleted_flag: Optional[bool] = None,
        forwarded_flag: Optional[bool] = None,
        has_reply: Optional[bool] = None,
        min_id: Optional[int] = None,
        query: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        exclude_message_types: Optional[List[str]] = None,
    ) -> int:
        clauses, params = self._build_where(
            case_number=case_number,
            device_uid=device_uid,
            conversation_id=conversation_id,
            app_key=app_key,
            sender_participant_id=sender_participant_id,
            receiver_participant_id=receiver_participant_id,
            message_type=message_type,
            has_attachment=has_attachment,
            evidence_id=evidence_id,
            deleted_flag=deleted_flag,
            forwarded_flag=forwarded_flag,
            has_reply=has_reply,
            min_id=min_id,
            query=query,
            date_from=date_from,
            date_to=date_to,
            exclude_message_types=exclude_message_types,
        )
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = self._connect()
        try:
            row = conn.execute(f"SELECT COUNT(*) AS count FROM messages {where_sql}", params).fetchone()
            return int(row["count"])
        finally:
            conn.close()
