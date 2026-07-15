"""Repositories for the ``conversations`` and ``conversation_members`` tables.

``conversations`` is application-agnostic: a WhatsApp group, a Telegram
channel, and a Signal 1:1 thread are all just rows distinguished by
``app_key``/``conversation_type``, never by a per-app table.
``conversation_members`` tracks a group's roster over time (join/leave),
separate from :class:`ParticipantRepository`'s per-conversation identity
rows referenced by messages.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from database.mft_database import MFTDatabase, get_db

WRITABLE_CONVERSATION_COLUMNS = (
    "case_number",
    "device_uid",
    "app_key",
    "external_conversation_id",
    "conversation_name",
    "conversation_type",
    "created_time",
    "evidence_id",
    "metadata_json",
)

_SORTABLE_CONVERSATION_COLUMNS = ("conversation_id", "conversation_name", "created_time", "conversation_type")
_DEFAULT_CONVERSATION_ORDER_BY = "conversation_id DESC"


class ConversationRepository:
    """CRUD/find/filter for the ``conversations`` table."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self):
        return self.db._connect()

    @staticmethod
    def _safe_order_by(order_by: str) -> str:
        parts = (order_by or "").strip().split()
        column = parts[0] if parts else ""
        direction = parts[1].upper() if len(parts) > 1 else "DESC"
        if column not in _SORTABLE_CONVERSATION_COLUMNS:
            return _DEFAULT_CONVERSATION_ORDER_BY
        if direction not in ("ASC", "DESC"):
            direction = "DESC"
        return f"{column} {direction}"

    def insert(self, fields: Dict[str, Any]) -> Dict[str, Any]:
        """Insert a new conversation row from ``fields`` and return the stored record."""
        if not fields.get("case_number") or not fields.get("device_uid") or not fields.get("app_key"):
            raise ValueError("insert() requires 'case_number', 'device_uid', and 'app_key'")

        payload = dict(fields)
        payload.setdefault("created_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        columns = [column for column in WRITABLE_CONVERSATION_COLUMNS if column in payload] + ["created_at"]
        values = [payload[column] for column in columns]
        placeholders = ", ".join("?" for _ in columns)
        column_list = ", ".join(columns)

        conn = self._connect()
        try:
            cursor = conn.execute(
                f"INSERT INTO conversations ({column_list}) VALUES ({placeholders})",
                values,
            )
            conn.commit()
            conversation_id = cursor.lastrowid
        finally:
            conn.close()
        return self.find_by_id(conversation_id)

    def find_by_id(self, conversation_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM conversations WHERE conversation_id = ?", (conversation_id,)
            ).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def find_by_external_id(
        self, case_number: str, device_uid: str, app_key: str, external_conversation_id: Optional[str]
    ) -> Optional[Dict[str, Any]]:
        """Look up an existing conversation by its natural key -- the basis for find-or-create dedup."""
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT * FROM conversations
                WHERE case_number = ? AND device_uid = ? AND app_key = ?
                  AND external_conversation_id IS ?
                """,
                (case_number, device_uid, app_key, external_conversation_id),
            ).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def update(self, conversation_id: int, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        columns = [column for column in WRITABLE_CONVERSATION_COLUMNS if column in fields]
        if not columns:
            return self.find_by_id(conversation_id)
        set_clause = ", ".join(f"{column} = ?" for column in columns)
        values = [fields[column] for column in columns] + [conversation_id]

        conn = self._connect()
        try:
            conn.execute(f"UPDATE conversations SET {set_clause} WHERE conversation_id = ?", values)
            conn.commit()
        finally:
            conn.close()
        return self.find_by_id(conversation_id)

    def filter(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        app_key: Optional[str] = None,
        conversation_type: Optional[str] = None,
        query: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        order_by: str = _DEFAULT_CONVERSATION_ORDER_BY,
    ) -> List[Dict[str, Any]]:
        clauses, params = self._build_where(
            case_number=case_number, device_uid=device_uid, app_key=app_key, conversation_type=conversation_type, query=query
        )
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM conversations {where_sql} ORDER BY {self._safe_order_by(order_by)}".strip()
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
        app_key: Optional[str] = None,
        conversation_type: Optional[str] = None,
        query: Optional[str] = None,
        *,
        require_messages: bool = False,
        exclude_system_only: bool = False,
        cleared_only: bool = False,
    ) -> int:
        clauses, params = self._build_where(
            case_number=case_number, device_uid=device_uid, app_key=app_key, conversation_type=conversation_type, query=query
        )
        if cleared_only:
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = conversations.conversation_id "
                "AND m.message_type != 'system')"
            )
        elif require_messages:
            clauses.append(
                "EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = conversations.conversation_id)"
            )
        if exclude_system_only and not cleared_only:
            clauses.append(
                "EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = conversations.conversation_id "
                "AND m.message_type != 'system')"
            )
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = self._connect()
        try:
            row = conn.execute(f"SELECT COUNT(*) AS count FROM conversations {where_sql}", params).fetchone()
            return int(row["count"])
        finally:
            conn.close()

    def list_summaries(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        app_key: Optional[str] = None,
        conversation_type: Optional[str] = None,
        query: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        *,
        require_messages: bool = False,
        exclude_system_only: bool = False,
        cleared_only: bool = False,
    ) -> List[Dict[str, Any]]:
        """Return conversations enriched with last-message preview and activity timestamp."""
        clauses, params = self._build_where(
            case_number=case_number,
            device_uid=device_uid,
            app_key=app_key,
            conversation_type=conversation_type,
            query=query,
            table_prefix="c",
        )
        if cleared_only:
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = c.conversation_id "
                "AND m.message_type != 'system')"
            )
        elif require_messages:
            clauses.append(
                "EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = c.conversation_id)"
            )
        if exclude_system_only and not cleared_only:
            clauses.append(
                "EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = c.conversation_id "
                "AND m.message_type != 'system')"
            )
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        last_message_filter = "" if cleared_only else " AND message_type != 'system'"
        sql = f"""
            SELECT
                c.*,
                lm.body AS last_message_body,
                lm.message_type AS last_message_type,
                lm.timestamp_utc AS last_activity,
                (
                    SELECT COUNT(*)
                    FROM messages m
                    WHERE m.conversation_id = c.conversation_id
                      AND m.message_type != 'system'
                ) AS message_count,
                (
                    SELECT COUNT(*)
                    FROM messages m
                    WHERE m.conversation_id = c.conversation_id
                ) AS total_message_count
            FROM conversations c
            LEFT JOIN messages lm ON lm.message_id = (
                SELECT message_id
                FROM messages
                WHERE conversation_id = c.conversation_id{last_message_filter}
                ORDER BY timestamp_utc DESC, message_id DESC
                LIMIT 1
            )
            {where_sql}
            ORDER BY (lm.timestamp_utc IS NULL), COALESCE(lm.timestamp_utc, c.created_time, c.created_at) DESC, c.conversation_id DESC
        """.strip()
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

    def _build_where(
        self,
        case_number: Optional[str],
        device_uid: Optional[str],
        app_key: Optional[str],
        conversation_type: Optional[str],
        query: Optional[str],
        table_prefix: str = "",
    ) -> Tuple[List[str], List[Any]]:
        prefix = f"{table_prefix}." if table_prefix else ""
        equality_filters = {
            "case_number": case_number,
            "device_uid": device_uid,
            "app_key": app_key,
            "conversation_type": conversation_type,
        }
        clauses: List[str] = []
        params: List[Any] = []
        for column, value in equality_filters.items():
            if value is not None:
                clauses.append(f"{prefix}{column} = ?")
                params.append(value)
        if query:
            clauses.append(
                f"({prefix}conversation_name LIKE ? OR {prefix}external_conversation_id LIKE ?)"
            )
            params.extend([f"%{query}%", f"%{query}%"])
        return clauses, params


class ConversationMemberRepository:
    """CRUD for the ``conversation_members`` group-roster table."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self):
        return self.db._connect()

    def add_member(
        self,
        conversation_id: int,
        participant_id: int,
        role: Optional[str] = None,
        joined_time: Optional[str] = None,
        left_time: Optional[str] = None,
        metadata_json: Optional[str] = None,
    ) -> Dict[str, Any]:
        conn = self._connect()
        try:
            cursor = conn.execute(
                """
                INSERT INTO conversation_members
                    (conversation_id, participant_id, role, joined_time, left_time, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    conversation_id,
                    participant_id,
                    role,
                    joined_time,
                    left_time,
                    metadata_json,
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                ),
            )
            conn.commit()
            member_id = cursor.lastrowid
        finally:
            conn.close()
        return self.find_by_id(member_id)

    def find_by_id(self, member_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM conversation_members WHERE member_id = ?", (member_id,)).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def list_by_conversation(self, conversation_id: int) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM conversation_members WHERE conversation_id = ? ORDER BY member_id",
                (conversation_id,),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()
