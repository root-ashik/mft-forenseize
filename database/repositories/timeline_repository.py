"""Repository for the ``timeline_events`` table -- the only place raw SQL against it runs.

Mirrors :class:`database.repositories.evidence_repository.EvidenceRepository`'s
shape (shared ``_build_where`` helper, whitelisted sort/filter columns,
``limit``/``offset`` pagination) so the Timeline Engine's search surface is
consistent with the Evidence Viewer's. ``dedup_key`` is a ``UNIQUE`` column
populated by every event source (see ``core.timeline.models.TimelineEvent``);
inserts use ``INSERT OR IGNORE`` against it, which is what makes rebuilding
a timeline (Phase 4.1's incremental build) safe to call repeatedly without
ever producing duplicate rows, independent of the source-level watermark
bookkeeping in :class:`TimelineSourceRepository`.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from database.mft_database import MFTDatabase, get_db

WRITABLE_COLUMNS = (
    "case_number",
    "device_uid",
    "case_id",
    "device_id",
    "evidence_id",
    "event_timestamp_utc",
    "event_timestamp_local",
    "source",
    "collector_name",
    "artifact_type",
    "category",
    "event_type",
    "title",
    "description",
    "severity",
    "source_file",
    "evidence_reference",
    "metadata_json",
    "dedup_key",
    "created_at",
)

_FILTERABLE_COLUMNS = (
    "case_number",
    "device_uid",
    "case_id",
    "device_id",
    "evidence_id",
    "source",
    "collector_name",
    "artifact_type",
    "category",
    "event_type",
    "severity",
)

_SORTABLE_COLUMNS = (
    "timeline_id",
    "event_timestamp_utc",
    "created_at",
    "event_type",
    "category",
    "severity",
)

_DEFAULT_ORDER_BY = "event_timestamp_utc ASC"


class TimelineRepository:
    """CRUD, search, filter, sort, and pagination for the ``timeline_events`` table."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self) -> sqlite3.Connection:
        return self.db._connect()

    @staticmethod
    def _safe_order_by(order_by: str) -> str:
        parts = (order_by or "").strip().split()
        column = parts[0] if parts else ""
        direction = parts[1].upper() if len(parts) > 1 else "ASC"
        if column not in _SORTABLE_COLUMNS:
            return _DEFAULT_ORDER_BY
        if direction not in ("ASC", "DESC"):
            direction = "ASC"
        return f"{column} {direction}"

    def _build_where(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        case_id: Optional[int] = None,
        device_id: Optional[int] = None,
        evidence_id: Optional[int] = None,
        source: Optional[str] = None,
        collector_name: Optional[str] = None,
        artifact_type: Optional[str] = None,
        category: Optional[str] = None,
        event_type: Optional[str] = None,
        severity: Optional[str] = None,
        keyword: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        bookmarked: Optional[bool] = None,
        has_evidence: Optional[bool] = None,
    ) -> Tuple[List[str], List[Any]]:
        equality_filters: Dict[str, Any] = {
            "case_number": case_number,
            "device_uid": device_uid,
            "case_id": case_id,
            "device_id": device_id,
            "evidence_id": evidence_id,
            "source": source,
            "collector_name": collector_name,
            "artifact_type": artifact_type,
            "category": category,
            "event_type": event_type,
            "severity": severity,
        }

        clauses: List[str] = []
        params: List[Any] = []

        for column, value in equality_filters.items():
            if value is not None:
                clauses.append(f"{column} = ?")
                params.append(value)

        if date_from is not None:
            clauses.append("event_timestamp_utc >= ?")
            params.append(date_from)
        if date_to is not None:
            clauses.append("event_timestamp_utc <= ?")
            params.append(date_to)

        if keyword:
            like_term = f"%{keyword}%"
            search_columns = ("title", "description", "source_file", "evidence_reference")
            search_clause = " OR ".join(f"{column} LIKE ?" for column in search_columns)
            clauses.append(f"({search_clause})")
            params.extend([like_term] * len(search_columns))

        if bookmarked:
            clauses.append("timeline_id IN (SELECT timeline_id FROM timeline_bookmarks)")

        if has_evidence is True:
            clauses.append("evidence_id IS NOT NULL")
        elif has_evidence is False:
            clauses.append("evidence_id IS NULL")

        return clauses, params

    # -- write path -----------------------------------------------------

    def insert_event(self, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Insert one event; returns ``None`` (not an error) if ``dedup_key`` already exists."""
        if not fields.get("case_number") or not fields.get("device_uid"):
            raise ValueError("insert_event() requires 'case_number' and 'device_uid'")
        if not fields.get("dedup_key"):
            raise ValueError("insert_event() requires 'dedup_key'")

        columns = [column for column in WRITABLE_COLUMNS if column in fields]
        values = [fields[column] for column in columns]
        placeholders = ", ".join("?" for _ in columns)
        column_list = ", ".join(columns)

        conn = self._connect()
        try:
            cursor = conn.execute(
                f"INSERT OR IGNORE INTO timeline_events ({column_list}) VALUES ({placeholders})",
                values,
            )
            conn.commit()
            if cursor.rowcount == 0:
                return None
            return self.find_by_id(cursor.lastrowid)
        finally:
            conn.close()

    def bulk_insert_events(self, events: List[Dict[str, Any]]) -> int:
        """Insert many events in a single connection/transaction.

        Returns the number of rows that were *actually* newly inserted
        (duplicates, matched by ``dedup_key``, are silently skipped). Used
        by :class:`core.timeline.builder.TimelineBuilder` so building a
        timeline for a large evidence set does one bounded batch of work
        instead of one connection per event.
        """
        if not events:
            return 0

        inserted = 0
        conn = self._connect()
        try:
            for fields in events:
                if not fields.get("dedup_key"):
                    raise ValueError("bulk_insert_events() requires every event to include 'dedup_key'")
                columns = [column for column in WRITABLE_COLUMNS if column in fields]
                values = [fields[column] for column in columns]
                placeholders = ", ".join("?" for _ in columns)
                column_list = ", ".join(columns)
                cursor = conn.execute(
                    f"INSERT OR IGNORE INTO timeline_events ({column_list}) VALUES ({placeholders})",
                    values,
                )
                if cursor.rowcount:
                    inserted += 1
            conn.commit()
        finally:
            conn.close()
        return inserted

    # -- read path --------------------------------------------------------

    def find_by_id(self, timeline_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM timeline_events WHERE timeline_id = ?", (timeline_id,)).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def find_by_dedup_key(self, dedup_key: str) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM timeline_events WHERE dedup_key = ?", (dedup_key,)).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def filter(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        case_id: Optional[int] = None,
        device_id: Optional[int] = None,
        evidence_id: Optional[int] = None,
        source: Optional[str] = None,
        collector_name: Optional[str] = None,
        artifact_type: Optional[str] = None,
        category: Optional[str] = None,
        event_type: Optional[str] = None,
        severity: Optional[str] = None,
        keyword: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        bookmarked: Optional[bool] = None,
        has_evidence: Optional[bool] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        order_by: str = _DEFAULT_ORDER_BY,
    ) -> List[Dict[str, Any]]:
        """AND-combined date range + category/collector/event-type/keyword search + sort + page.

        ``order_by`` is validated against a whitelist before being
        interpolated into SQL (see :meth:`_safe_order_by`). ``limit``/
        ``offset`` make this pagination-ready -- callers should never need
        to load a whole case's timeline into memory at once.
        """
        clauses, params = self._build_where(
            case_number=case_number,
            device_uid=device_uid,
            case_id=case_id,
            device_id=device_id,
            evidence_id=evidence_id,
            source=source,
            collector_name=collector_name,
            artifact_type=artifact_type,
            category=category,
            event_type=event_type,
            severity=severity,
            keyword=keyword,
            date_from=date_from,
            date_to=date_to,
            bookmarked=bookmarked,
            has_evidence=has_evidence,
        )

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        safe_order_by = self._safe_order_by(order_by)
        sql = f"SELECT * FROM timeline_events {where_sql} ORDER BY {safe_order_by}".strip()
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
        case_id: Optional[int] = None,
        device_id: Optional[int] = None,
        evidence_id: Optional[int] = None,
        source: Optional[str] = None,
        collector_name: Optional[str] = None,
        artifact_type: Optional[str] = None,
        category: Optional[str] = None,
        event_type: Optional[str] = None,
        severity: Optional[str] = None,
        keyword: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        bookmarked: Optional[bool] = None,
        has_evidence: Optional[bool] = None,
    ) -> int:
        """Count rows matching the same filter dimensions :meth:`filter` accepts."""
        clauses, params = self._build_where(
            case_number=case_number,
            device_uid=device_uid,
            case_id=case_id,
            device_id=device_id,
            evidence_id=evidence_id,
            source=source,
            collector_name=collector_name,
            artifact_type=artifact_type,
            category=category,
            event_type=event_type,
            severity=severity,
            keyword=keyword,
            date_from=date_from,
            date_to=date_to,
            bookmarked=bookmarked,
            has_evidence=has_evidence,
        )
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT COUNT(*) AS count FROM timeline_events {where_sql}"

        conn = self._connect()
        try:
            row = conn.execute(sql, params).fetchone()
            return int(row["count"])
        finally:
            conn.close()

    # -- lightweight filter metadata (for populating dropdowns) -----------

    def _list_distinct(self, column: str, case_number: str, device_uid: Optional[str] = None) -> List[str]:
        conn = self._connect()
        try:
            if device_uid:
                rows = conn.execute(
                    f"SELECT DISTINCT {column} FROM timeline_events "
                    f"WHERE case_number = ? AND device_uid = ? AND {column} IS NOT NULL AND {column} != '' "
                    f"ORDER BY {column}",
                    (case_number, device_uid),
                ).fetchall()
            else:
                rows = conn.execute(
                    f"SELECT DISTINCT {column} FROM timeline_events "
                    f"WHERE case_number = ? AND {column} IS NOT NULL AND {column} != '' "
                    f"ORDER BY {column}",
                    (case_number,),
                ).fetchall()
            return [row[column] for row in rows]
        finally:
            conn.close()

    def list_distinct_event_types(self, case_number: str, device_uid: Optional[str] = None) -> List[str]:
        return self._list_distinct("event_type", case_number, device_uid)

    def list_distinct_categories(self, case_number: str, device_uid: Optional[str] = None) -> List[str]:
        return self._list_distinct("category", case_number, device_uid)

    def list_distinct_collectors(self, case_number: str, device_uid: Optional[str] = None) -> List[str]:
        return self._list_distinct("collector_name", case_number, device_uid)
