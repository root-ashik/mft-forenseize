"""Repository for unified cross-application messaging search and analytics queries.

All SQL for Phase 6.2 global search lives here. Higher layers
(:mod:`core.messaging.search_engine`, :mod:`core.messaging.analytics`) must
not construct ad-hoc SQL against messaging tables.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Optional, Tuple

from database.mft_database import MFTDatabase, get_db

_SORTABLE_COLUMNS = ("timestamp_utc", "message_id", "message_type")
_DEFAULT_ORDER_BY = "timestamp_utc DESC"


@dataclass
class MessagingSearchFilters:
    """AND-combined filters for unified messaging search."""

    case_number: Optional[str] = None
    device_uid: Optional[str] = None
    app_key: Optional[str] = None
    keyword: Optional[str] = None
    conversation_name: Optional[str] = None
    participant_name: Optional[str] = None
    phone_number: Optional[str] = None
    username: Optional[str] = None
    jid: Optional[str] = None
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    message_type: Optional[str] = None
    attachment_type: Optional[str] = None
    evidence_id: Optional[int] = None
    timeline_event_type: Optional[str] = None
    has_reply: Optional[bool] = None
    forwarded_only: Optional[bool] = None
    edited_only: Optional[bool] = None
    pinned_only: Optional[bool] = None
    has_attachment: Optional[bool] = None
    has_location: Optional[bool] = None
    has_contact: Optional[bool] = None
    has_poll: Optional[bool] = None
    has_call: Optional[bool] = None
    unread_only: Optional[bool] = None
    conversation_id: Optional[int] = None
    participant_id: Optional[int] = None


class MessagingSearchRepository:
    """Indexed, paginated search and analytics SQL over messaging tables."""

    _BASE_SELECT = """
        SELECT
            m.message_id,
            m.case_number,
            m.device_uid,
            m.conversation_id,
            m.app_key,
            m.external_message_id,
            m.timestamp_utc,
            m.message_type,
            m.body,
            m.forwarded_flag,
            m.edited_flag,
            m.reply_to_message_id,
            m.attachment_id,
            m.evidence_id AS message_evidence_id,
            m.metadata_json,
            c.conversation_name,
            c.conversation_type,
            c.external_conversation_id,
            sp.participant_id AS sender_participant_id,
            sp.display_name AS sender_name,
            sp.phone AS sender_phone,
            sp.username AS sender_username,
            sp.profile_identifier AS sender_profile_id,
            ma.display_name AS app_display_name,
            a.attachment_id AS joined_attachment_id,
            a.mime_type AS attachment_mime_type,
            a.filename AS attachment_filename,
            a.evidence_id AS attachment_evidence_id,
            te.timeline_id,
            te.dedup_key AS timeline_dedup_key,
            te.event_type AS timeline_event_type
        FROM messages m
        JOIN conversations c ON c.conversation_id = m.conversation_id
        LEFT JOIN participants sp ON sp.participant_id = m.sender_participant_id
        LEFT JOIN messaging_apps ma ON ma.app_key = m.app_key
        LEFT JOIN attachments a ON a.message_id = m.message_id
        LEFT JOIN timeline_events te ON te.dedup_key = (
            'messaging:' || m.app_key || ':' || m.conversation_id || ':' || m.external_message_id
        )
    """

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self) -> sqlite3.Connection:
        return self.db._connect()

    @staticmethod
    def _safe_order_by(order_by: str) -> str:
        parts = (order_by or "").strip().split()
        column = parts[0] if parts else "timestamp_utc"
        direction = parts[1].upper() if len(parts) > 1 else "DESC"
        if column not in _SORTABLE_COLUMNS:
            column = "timestamp_utc"
        if direction not in ("ASC", "DESC"):
            direction = "DESC"
        return f"m.{column} {direction}"

    def _build_where(self, filters: MessagingSearchFilters) -> Tuple[List[str], List[Any]]:
        clauses: List[str] = []
        params: List[Any] = []

        if filters.case_number:
            clauses.append("m.case_number = ?")
            params.append(filters.case_number)
        if filters.device_uid:
            clauses.append("m.device_uid = ?")
            params.append(filters.device_uid)
        if filters.app_key:
            clauses.append("m.app_key = ?")
            params.append(filters.app_key)
        if filters.conversation_id:
            clauses.append("m.conversation_id = ?")
            params.append(filters.conversation_id)
        if filters.participant_id:
            clauses.append("m.sender_participant_id = ?")
            params.append(filters.participant_id)
        if filters.message_type:
            clauses.append("m.message_type = ?")
            params.append(filters.message_type)
        if filters.date_from:
            clauses.append("m.timestamp_utc >= ?")
            params.append(filters.date_from)
        if filters.date_to:
            clauses.append("m.timestamp_utc <= ?")
            params.append(filters.date_to)

        if filters.conversation_name:
            clauses.append("c.conversation_name LIKE ?")
            params.append(f"%{filters.conversation_name}%")
        if filters.participant_name:
            clauses.append("sp.display_name LIKE ?")
            params.append(f"%{filters.participant_name}%")
        if filters.phone_number:
            clauses.append("(sp.phone LIKE ? OR sp.profile_identifier LIKE ?)")
            like = f"%{filters.phone_number}%"
            params.extend([like, like])
        if filters.username:
            clauses.append("sp.username LIKE ?")
            params.append(f"%{filters.username}%")
        if filters.jid:
            clauses.append("(sp.profile_identifier LIKE ? OR m.metadata_json LIKE ?)")
            like = f"%{filters.jid}%"
            params.extend([like, like])

        if filters.keyword:
            clauses.append(
                "(m.body LIKE ? OR c.conversation_name LIKE ? OR sp.display_name LIKE ? "
                "OR sp.username LIKE ? OR sp.profile_identifier LIKE ?)"
            )
            like = f"%{filters.keyword}%"
            params.extend([like, like, like, like, like])

        if filters.attachment_type:
            clauses.append("a.mime_type LIKE ?")
            params.append(f"%{filters.attachment_type}%")

        if filters.evidence_id is not None:
            clauses.append("(m.evidence_id = ? OR a.evidence_id = ?)")
            params.extend([filters.evidence_id, filters.evidence_id])

        if filters.timeline_event_type:
            clauses.append(
                """
                EXISTS (
                    SELECT 1 FROM timeline_events te2
                    WHERE te2.dedup_key = (
                        'messaging:' || m.app_key || ':' || m.conversation_id || ':' || m.external_message_id
                    )
                    AND te2.event_type = ?
                )
                """
            )
            params.append(filters.timeline_event_type)

        if filters.has_reply is True:
            clauses.append("m.reply_to_message_id IS NOT NULL")
        elif filters.has_reply is False:
            clauses.append("m.reply_to_message_id IS NULL")

        if filters.forwarded_only is True:
            clauses.append("m.forwarded_flag = 1")
        elif filters.forwarded_only is False:
            clauses.append("m.forwarded_flag = 0")

        if filters.edited_only is True:
            clauses.append("m.edited_flag = 1")
        elif filters.edited_only is False:
            clauses.append("m.edited_flag = 0")

        if filters.pinned_only is True:
            clauses.append("(m.metadata_json LIKE '%\"pinned\": true%' OR m.metadata_json LIKE '%\"pinned\": 1%')")
        elif filters.pinned_only is False:
            clauses.append(
                "(m.metadata_json IS NULL OR (m.metadata_json NOT LIKE '%\"pinned\": true%' "
                "AND m.metadata_json NOT LIKE '%\"pinned\": 1%'))"
            )

        if filters.has_attachment is True:
            clauses.append("(m.attachment_id IS NOT NULL OR a.attachment_id IS NOT NULL)")
        elif filters.has_attachment is False:
            clauses.append("m.attachment_id IS NULL AND a.attachment_id IS NULL")

        if filters.has_location is True:
            clauses.append("EXISTS (SELECT 1 FROM message_locations ml WHERE ml.message_id = m.message_id)")
        elif filters.has_location is False:
            clauses.append("NOT EXISTS (SELECT 1 FROM message_locations ml WHERE ml.message_id = m.message_id)")

        if filters.has_contact is True:
            clauses.append("m.message_type = 'contact'")
        elif filters.has_contact is False:
            clauses.append("m.message_type != 'contact'")

        if filters.has_poll is True:
            clauses.append(
                "(m.metadata_json LIKE '%poll_options%' OR m.metadata_json LIKE '%poll_question%')"
            )
        elif filters.has_poll is False:
            clauses.append(
                "(m.metadata_json IS NULL OR (m.metadata_json NOT LIKE '%poll_options%' "
                "AND m.metadata_json NOT LIKE '%poll_question%'))"
            )

        if filters.has_call is True:
            clauses.append(
                "(m.message_type = 'call' OR EXISTS (SELECT 1 FROM message_calls mc WHERE mc.message_id = m.message_id))"
            )
        elif filters.has_call is False:
            clauses.append(
                "(m.message_type != 'call' AND NOT EXISTS (SELECT 1 FROM message_calls mc WHERE mc.message_id = m.message_id))"
            )

        if filters.unread_only is True:
            clauses.append(
                "(m.metadata_json LIKE '%\"read_state\": 0%' OR m.metadata_json LIKE '%\"read_state\":0%')"
            )
        elif filters.unread_only is False:
            clauses.append(
                "(m.metadata_json IS NULL OR (m.metadata_json NOT LIKE '%\"read_state\": 0%' "
                "AND m.metadata_json NOT LIKE '%\"read_state\":0%'))"
            )

        return clauses, params

    def search_messages(
        self,
        filters: MessagingSearchFilters,
        *,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        order_by: str = _DEFAULT_ORDER_BY,
    ) -> List[Dict[str, Any]]:
        clauses, params = self._build_where(filters)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"{self._BASE_SELECT} {where_sql} GROUP BY m.message_id ORDER BY {self._safe_order_by(order_by)}"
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

    def count_messages(self, filters: MessagingSearchFilters) -> int:
        clauses, params = self._build_where(filters)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT COUNT(DISTINCT m.message_id) AS count
            FROM messages m
            JOIN conversations c ON c.conversation_id = m.conversation_id
            LEFT JOIN participants sp ON sp.participant_id = m.sender_participant_id
            LEFT JOIN attachments a ON a.message_id = m.message_id
            {where_sql}
        """
        conn = self._connect()
        try:
            row = conn.execute(sql, params).fetchone()
            return int(row["count"]) if row else 0
        finally:
            conn.close()

    def iter_messages(
        self,
        filters: MessagingSearchFilters,
        *,
        batch_size: int = 1000,
        order_by: str = _DEFAULT_ORDER_BY,
    ) -> Iterator[List[Dict[str, Any]]]:
        offset = 0
        while True:
            batch = self.search_messages(filters, limit=batch_size, offset=offset, order_by=order_by)
            if not batch:
                break
            yield batch
            if len(batch) < batch_size:
                break
            offset += batch_size

    def search_conversations(
        self,
        filters: MessagingSearchFilters,
        *,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if filters.case_number:
            clauses.append("c.case_number = ?")
            params.append(filters.case_number)
        if filters.device_uid:
            clauses.append("c.device_uid = ?")
            params.append(filters.device_uid)
        if filters.app_key:
            clauses.append("c.app_key = ?")
            params.append(filters.app_key)
        if filters.conversation_name:
            clauses.append("c.conversation_name LIKE ?")
            params.append(f"%{filters.conversation_name}%")
        if filters.keyword:
            clauses.append("(c.conversation_name LIKE ? OR c.external_conversation_id LIKE ?)")
            like = f"%{filters.keyword}%"
            params.extend([like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT c.*, ma.display_name AS app_display_name,
                   COUNT(m.message_id) AS message_count,
                   MAX(m.timestamp_utc) AS last_message_time
            FROM conversations c
            LEFT JOIN messaging_apps ma ON ma.app_key = c.app_key
            LEFT JOIN messages m ON m.conversation_id = c.conversation_id
            {where_sql}
            GROUP BY c.conversation_id
            ORDER BY last_message_time DESC
        """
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

    def search_participants(
        self,
        filters: MessagingSearchFilters,
        *,
        limit: Optional[int] = 100,
        offset: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        if not filters.case_number:
            return []
        clauses = ["c.case_number = ?"]
        params: List[Any] = [filters.case_number]
        if filters.device_uid:
            clauses.append("c.device_uid = ?")
            params.append(filters.device_uid)
        if filters.app_key:
            clauses.append("c.app_key = ?")
            params.append(filters.app_key)

        term = filters.participant_name or filters.keyword or filters.phone_number or filters.username or filters.jid
        if term:
            clauses.append(
                "(p.display_name LIKE ? OR p.phone LIKE ? OR p.username LIKE ? OR p.profile_identifier LIKE ?)"
            )
            like = f"%{term}%"
            params.extend([like, like, like, like])

        where_sql = " AND ".join(clauses)
        sql = f"""
            SELECT p.*, c.conversation_name, c.app_key, c.device_uid, ma.display_name AS app_display_name
            FROM participants p
            JOIN conversations c ON c.conversation_id = p.conversation_id
            LEFT JOIN messaging_apps ma ON ma.app_key = c.app_key
            WHERE {where_sql}
            ORDER BY p.participant_id
        """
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

    # -- analytics SQL ----------------------------------------------------

    def top_contacts(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        *,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        clauses = ["m.case_number = ?"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append("m.device_uid = ?")
            params.append(device_uid)
        where_sql = " AND ".join(clauses)
        sql = f"""
            SELECT
                sp.profile_identifier AS contact_key,
                sp.display_name,
                sp.phone,
                sp.username,
                COUNT(m.message_id) AS message_count,
                COUNT(DISTINCT m.conversation_id) AS conversation_count,
                COUNT(DISTINCT m.app_key) AS app_count,
                MIN(m.timestamp_utc) AS first_contact,
                MAX(m.timestamp_utc) AS last_contact
            FROM messages m
            JOIN participants sp ON sp.participant_id = m.sender_participant_id
            WHERE {where_sql} AND sp.profile_identifier IS NOT NULL AND sp.profile_identifier != 'self'
            GROUP BY sp.profile_identifier
            ORDER BY message_count DESC
            LIMIT ?
        """
        params.append(limit)
        conn = self._connect()
        try:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()

    def most_active_conversations(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        *,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        clauses = ["c.case_number = ?"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append("c.device_uid = ?")
            params.append(device_uid)
        where_sql = " AND ".join(clauses)
        sql = f"""
            SELECT c.conversation_id, c.conversation_name, c.app_key, c.conversation_type,
                   COUNT(m.message_id) AS message_count,
                   MIN(m.timestamp_utc) AS first_message,
                   MAX(m.timestamp_utc) AS last_message
            FROM conversations c
            JOIN messages m ON m.conversation_id = c.conversation_id
            WHERE {where_sql}
            GROUP BY c.conversation_id
            ORDER BY message_count DESC
            LIMIT ?
        """
        params.append(limit)
        conn = self._connect()
        try:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()

    def messages_per_day(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clauses = ["case_number = ?"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append("device_uid = ?")
            params.append(device_uid)
        where_sql = " AND ".join(clauses)
        sql = f"""
            SELECT substr(timestamp_utc, 1, 10) AS day, COUNT(*) AS message_count
            FROM messages
            WHERE {where_sql}
            GROUP BY day
            ORDER BY day
        """
        conn = self._connect()
        try:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()

    def messages_per_hour(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clauses = ["case_number = ?"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append("device_uid = ?")
            params.append(device_uid)
        where_sql = " AND ".join(clauses)
        sql = f"""
            SELECT substr(timestamp_utc, 12, 2) AS hour, COUNT(*) AS message_count
            FROM messages
            WHERE {where_sql}
            GROUP BY hour
            ORDER BY hour
        """
        conn = self._connect()
        try:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()

    def media_counts(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clauses = ["case_number = ?"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append("device_uid = ?")
            params.append(device_uid)
        where_sql = " AND ".join(clauses)
        sql = f"""
            SELECT message_type, COUNT(*) AS count
            FROM messages
            WHERE {where_sql}
            GROUP BY message_type
            ORDER BY count DESC
        """
        conn = self._connect()
        try:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()

    def attachment_statistics(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
    ) -> Dict[str, Any]:
        clauses = ["m.case_number = ?"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append("m.device_uid = ?")
            params.append(device_uid)
        where_sql = " AND ".join(clauses)
        conn = self._connect()
        try:
            totals = conn.execute(
                f"""
                SELECT COUNT(a.attachment_id) AS attachment_count,
                       SUM(COALESCE(a.size, 0)) AS total_bytes,
                       SUM(CASE WHEN a.evidence_id IS NOT NULL THEN 1 ELSE 0 END) AS linked_evidence_count
                FROM attachments a
                JOIN messages m ON m.message_id = a.message_id
                WHERE {where_sql}
                """,
                params,
            ).fetchone()
            mime_rows = conn.execute(
                f"""
                SELECT a.mime_type, COUNT(*) AS count
                FROM attachments a
                JOIN messages m ON m.message_id = a.message_id
                WHERE {where_sql} AND a.mime_type IS NOT NULL
                GROUP BY a.mime_type
                ORDER BY count DESC
                LIMIT 20
                """,
                params,
            ).fetchall()
            return {
                "attachment_count": int(totals["attachment_count"] or 0),
                "total_bytes": int(totals["total_bytes"] or 0),
                "linked_evidence_count": int(totals["linked_evidence_count"] or 0),
                "mime_types": [dict(row) for row in mime_rows],
            }
        finally:
            conn.close()

    def most_common_emoji(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        *,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        clauses = ["m.case_number = ?"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append("m.device_uid = ?")
            params.append(device_uid)
        where_sql = " AND ".join(clauses)
        sql = f"""
            SELECT mr.reaction AS emoji, COUNT(*) AS count
            FROM message_reactions mr
            JOIN messages m ON m.message_id = mr.message_id
            WHERE {where_sql}
            GROUP BY mr.reaction
            ORDER BY count DESC
            LIMIT ?
        """
        params.append(limit)
        conn = self._connect()
        try:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()

    def call_statistics(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
    ) -> Dict[str, Any]:
        clauses = ["c.case_number = ?"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append("c.device_uid = ?")
            params.append(device_uid)
        where_sql = " AND ".join(clauses)
        conn = self._connect()
        try:
            row = conn.execute(
                f"""
                SELECT COUNT(*) AS call_count,
                       SUM(COALESCE(mc.duration_seconds, 0)) AS total_duration_seconds,
                       SUM(CASE WHEN mc.call_type = 'video' THEN 1 ELSE 0 END) AS video_calls,
                       SUM(CASE WHEN mc.call_type = 'voice' THEN 1 ELSE 0 END) AS voice_calls
                FROM message_calls mc
                JOIN conversations c ON c.conversation_id = mc.conversation_id
                WHERE {where_sql}
                """,
                params,
            ).fetchone()
            return dict(row) if row else {"call_count": 0}
        finally:
            conn.close()

    def group_statistics(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
    ) -> Dict[str, Any]:
        clauses = ["case_number = ?", "conversation_type IN ('group', 'channel')"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append("device_uid = ?")
            params.append(device_uid)
        where_sql = " AND ".join(clauses)
        conn = self._connect()
        try:
            row = conn.execute(
                f"""
                SELECT COUNT(*) AS group_count,
                       SUM(CASE WHEN conversation_type = 'group' THEN 1 ELSE 0 END) AS groups,
                       SUM(CASE WHEN conversation_type = 'channel' THEN 1 ELSE 0 END) AS channels
                FROM conversations
                WHERE {where_sql}
                """,
                params,
            ).fetchone()
            return dict(row) if row else {"group_count": 0}
        finally:
            conn.close()

    def application_usage(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clauses = ["m.case_number = ?"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append("m.device_uid = ?")
            params.append(device_uid)
        where_sql = " AND ".join(clauses)
        sql = f"""
            SELECT m.app_key, ma.display_name, COUNT(m.message_id) AS message_count,
                   COUNT(DISTINCT m.conversation_id) AS conversation_count
            FROM messages m
            LEFT JOIN messaging_apps ma ON ma.app_key = m.app_key
            WHERE {where_sql}
            GROUP BY m.app_key
            ORDER BY message_count DESC
        """
        conn = self._connect()
        try:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()

    def conversation_durations(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        *,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        clauses = ["c.case_number = ?"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append("c.device_uid = ?")
            params.append(device_uid)
        where_sql = " AND ".join(clauses)
        sql = f"""
            SELECT c.conversation_id, c.conversation_name, c.app_key,
                   MIN(m.timestamp_utc) AS first_message,
                   MAX(m.timestamp_utc) AS last_message,
                   COUNT(m.message_id) AS message_count
            FROM conversations c
            JOIN messages m ON m.conversation_id = c.conversation_id
            WHERE {where_sql}
            GROUP BY c.conversation_id
            ORDER BY message_count DESC
            LIMIT ?
        """
        params.append(limit)
        conn = self._connect()
        try:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()

    def communication_edges(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Participant ↔ conversation message counts for graph construction."""
        clauses = ["m.case_number = ?"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append("m.device_uid = ?")
            params.append(device_uid)
        where_sql = " AND ".join(clauses)
        sql = f"""
            SELECT
                sp.profile_identifier AS participant_key,
                sp.display_name AS participant_name,
                m.conversation_id,
                c.conversation_name,
                c.conversation_type,
                m.app_key,
                COUNT(m.message_id) AS message_count
            FROM messages m
            JOIN participants sp ON sp.participant_id = m.sender_participant_id
            JOIN conversations c ON c.conversation_id = m.conversation_id
            WHERE {where_sql} AND sp.profile_identifier IS NOT NULL
            GROUP BY sp.profile_identifier, m.conversation_id, m.app_key
        """
        conn = self._connect()
        try:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()

    def participant_memberships(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clauses = ["c.case_number = ?"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append("c.device_uid = ?")
            params.append(device_uid)
        where_sql = " AND ".join(clauses)
        sql = f"""
            SELECT p.profile_identifier AS participant_key, p.display_name,
                   c.conversation_id, c.conversation_name, c.conversation_type, c.app_key
            FROM conversation_members cm
            JOIN participants p ON p.participant_id = cm.participant_id
            JOIN conversations c ON c.conversation_id = cm.conversation_id
            WHERE {where_sql}
        """
        conn = self._connect()
        try:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()
