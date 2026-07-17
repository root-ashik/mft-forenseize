"""Repository for the ``evidence`` table -- the single source of raw SQL against it.

Every other consumer (``core.evidence.manager.EvidenceManager``, the
Evidence Viewer, and any future Timeline/Reports/Search modules) reads and
writes evidence rows through this class instead of holding a ``sqlite3``
connection directly. Column names mirror the forensic field list from
Phase 3.1 (see ``FORENSIC_ARCHITECTURE.md``); legacy Phase 1/2 columns
(``path``, ``file_type``, ``case_number``/``device_uid``) are kept
alongside their Phase 3 counterparts (``destination_path``,
``extension``, ``case_id``/``device_id``) for backward compatibility.

Phase 3.3 folds free-text search, sort, and pagination into :meth:`filter`
(shared with :meth:`count` via :meth:`_build_where`) so the Evidence Viewer
can express "search + filter + sort + page N" as a single, safely
parameterized query instead of loading every row and post-processing in
Python.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from database.mft_database import MFTDatabase, get_db

#: Columns `insert()`/`update()` are allowed to write. Whitelisting like
#: this (rather than interpolating caller-supplied keys directly into SQL)
#: means a bad/typo'd field name is silently ignored instead of becoming a
#: SQL-injection surface.
WRITABLE_COLUMNS = (
    "case_number",
    "device_uid",
    "case_id",
    "device_id",
    "collector_name",
    "category",
    "artifact_type",
    "filename",
    "extension",
    "source_path",
    "path",
    "destination_path",
    "size",
    "sha256",
    "md5",
    "created_time",
    "modified_time",
    "accessed_time",
    "acquired_time",
    "file_type",
    "mime_type",
    "integrity_status",
    "acquisition_status",
    "deleted_flag",
    "recovered_flag",
    "bookmark_flag",
)

#: Columns that accept simple equality filtering in :meth:`EvidenceRepository.filter`.
_FILTERABLE_COLUMNS = (
    "case_number",
    "device_uid",
    "case_id",
    "device_id",
    "collector_name",
    "category",
    "artifact_type",
    "extension",
    "file_type",
    "mime_type",
    "integrity_status",
    "acquisition_status",
    "deleted_flag",
    "recovered_flag",
    "bookmark_flag",
)

#: Columns scanned by :meth:`EvidenceRepository.search`/the ``query`` filter
#: (case-insensitive substring match).
_SEARCHABLE_COLUMNS = (
    "filename",
    "path",
    "source_path",
    "destination_path",
    "category",
    "artifact_type",
    "collector_name",
    "extension",
    "file_type",
    "sha256",
    "md5",
)

#: Columns :meth:`EvidenceRepository.filter`/``order_by`` is allowed to sort
#: by -- whitelisted so a caller-supplied sort key can never be used to
#: inject arbitrary SQL via ``ORDER BY``.
_SORTABLE_COLUMNS = (
    "id",
    "filename",
    "size",
    "created_time",
    "modified_time",
    "acquired_time",
    "category",
    "extension",
    "collector_name",
    "acquisition_status",
    "integrity_status",
)

#: Columns a date-range filter is allowed to target.
_DATE_RANGE_COLUMNS = ("created_time", "modified_time", "acquired_time")

_DEFAULT_ORDER_BY = "acquired_time DESC"


class EvidenceRepository:
    """CRUD, search, filter, sort, and pagination query methods for the ``evidence`` table."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self):
        return self.db._connect()

    @staticmethod
    def _as_bool_int(value: Any) -> int:
        return 1 if value else 0

    @staticmethod
    def _safe_order_by(order_by: str) -> str:
        """Validate a caller-supplied ``"<column> <ASC|DESC>"`` string against a whitelist.

        Falls back to the default sort whenever the requested column isn't
        recognized, so a bad/unexpected sort key degrades gracefully
        instead of raising or (were this string interpolated unchecked)
        becoming a SQL-injection surface.
        """
        parts = (order_by or "").strip().split()
        column = parts[0] if parts else ""
        direction = parts[1].upper() if len(parts) > 1 else "DESC"
        if column not in _SORTABLE_COLUMNS:
            return _DEFAULT_ORDER_BY
        if direction not in ("ASC", "DESC"):
            direction = "DESC"
        return f"{column} {direction}"

    # -- shared WHERE-clause builder (filter + count) ----------------------

    def _build_where(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        category: Optional[str] = None,
        artifact_type: Optional[str] = None,
        extension: Optional[str] = None,
        collector_name: Optional[str] = None,
        acquisition_status: Optional[str] = None,
        integrity_status: Optional[str] = None,
        bookmark_flag: Optional[bool] = None,
        deleted_flag: Optional[bool] = None,
        recovered_flag: Optional[bool] = None,
        deleted_or_recovered: Optional[bool] = None,
        min_size: Optional[int] = None,
        max_size: Optional[int] = None,
        min_id: Optional[int] = None,
        query: Optional[str] = None,
        hash_query: Optional[str] = None,
        date_column: str = "acquired_time",
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        category_prefix: Optional[str] = None,
        category_prefix_in: Optional[List[str]] = None,
        category_in: Optional[List[str]] = None,
        extension_in: Optional[List[str]] = None,
        path_contains: Optional[str] = None,
        timeline_linked: Optional[bool] = None,
        conversation_linked: Optional[bool] = None,
        parser_ready: Optional[bool] = None,
        acquisition_source: Optional[str] = None,
    ) -> Tuple[List[str], List[Any]]:
        equality_filters: Dict[str, Any] = {
            "case_number": case_number,
            "device_uid": device_uid,
            "category": category,
            "artifact_type": artifact_type,
            "extension": extension,
            "collector_name": collector_name,
            "acquisition_status": acquisition_status,
            "integrity_status": integrity_status,
        }

        clauses: List[str] = []
        params: List[Any] = []

        for column, value in equality_filters.items():
            if value is not None:
                clauses.append(f"{column} = ?")
                params.append(value)

        for column, flag_value in (
            ("bookmark_flag", bookmark_flag),
            ("deleted_flag", deleted_flag),
            ("recovered_flag", recovered_flag),
        ):
            if flag_value is not None:
                clauses.append(f"{column} = ?")
                params.append(self._as_bool_int(flag_value))

        if deleted_or_recovered:
            clauses.append("(deleted_flag = 1 OR recovered_flag = 1)")

        if min_size is not None:
            clauses.append("size >= ?")
            params.append(min_size)
        if max_size is not None:
            clauses.append("size <= ?")
            params.append(max_size)
        if min_id is not None:
            # Strictly-greater-than cursor for incremental consumers (e.g.
            # the Timeline Engine) that only want rows added since the last
            # highest ``id`` they processed -- never re-scan the whole table.
            clauses.append("id > ?")
            params.append(min_id)

        if date_from is not None or date_to is not None:
            safe_date_column = date_column if date_column in _DATE_RANGE_COLUMNS else "acquired_time"
            if date_from is not None:
                clauses.append(f"{safe_date_column} >= ?")
                params.append(date_from)
            if date_to is not None:
                clauses.append(f"{safe_date_column} <= ?")
                params.append(date_to)

        if query:
            like_term = f"%{query}%"
            search_clause = " OR ".join(f"{column} LIKE ?" for column in _SEARCHABLE_COLUMNS)
            clauses.append(f"({search_clause})")
            params.extend([like_term] * len(_SEARCHABLE_COLUMNS))

        if hash_query:
            hash_like_term = f"%{hash_query}%"
            clauses.append("(sha256 LIKE ? OR md5 LIKE ?)")
            params.extend([hash_like_term, hash_like_term])

        if category_prefix:
            clauses.append("category LIKE ?")
            params.append(f"{category_prefix}%")

        if category_prefix_in:
            prefix_clauses = ["category LIKE ?" for _ in category_prefix_in]
            clauses.append(f"({' OR '.join(prefix_clauses)})")
            params.extend(f"{prefix}%" for prefix in category_prefix_in)

        if category_in:
            placeholders = ", ".join("?" for _ in category_in)
            clauses.append(f"category IN ({placeholders})")
            params.extend(category_in)

        if extension_in:
            placeholders = ", ".join("?" for _ in extension_in)
            clauses.append(f"LOWER(extension) IN ({placeholders})")
            params.extend([ext.lower() for ext in extension_in])

        if path_contains:
            like_term = f"%{path_contains}%"
            clauses.append(
                "(LOWER(path) LIKE ? OR LOWER(destination_path) LIKE ? OR LOWER(source_path) LIKE ? OR LOWER(filename) LIKE ?)"
            )
            params.extend([like_term.lower()] * 4)

        if timeline_linked is True:
            clauses.append(
                "EXISTS (SELECT 1 FROM timeline_events te WHERE te.evidence_id = evidence.id)"
            )
        elif timeline_linked is False:
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM timeline_events te WHERE te.evidence_id = evidence.id)"
            )

        if conversation_linked is True:
            clauses.append(
                "EXISTS (SELECT 1 FROM attachments a WHERE a.evidence_id = evidence.id)"
            )
        elif conversation_linked is False:
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM attachments a WHERE a.evidence_id = evidence.id)"
            )

        if parser_ready is True:
            clauses.append(
                "("
                "LOWER(extension) IN ('db', 'sqlite', 'sqlite3', 'db3', 'sql') "
                "AND LOWER(filename) NOT LIKE '%crypt%' "
                "AND LOWER(filename) NOT LIKE '%.enc%' "
                "AND (integrity_status IS NULL OR integrity_status = '' OR integrity_status = 'verified')"
                ")"
            )
        elif parser_ready is False:
            clauses.append(
                "NOT ("
                "LOWER(extension) IN ('db', 'sqlite', 'sqlite3', 'db3', 'sql') "
                "AND LOWER(filename) NOT LIKE '%crypt%' "
                "AND LOWER(filename) NOT LIKE '%.enc%' "
                "AND (integrity_status IS NULL OR integrity_status = '' OR integrity_status = 'verified')"
                ")"
            )

        if acquisition_source:
            source_key = acquisition_source.lower()
            if source_key == "connector":
                clauses.append("(LOWER(collector_name) LIKE '%connector%')")
            elif source_key == "adb":
                clauses.append(
                    "(collector_name IS NOT NULL AND collector_name != '' AND LOWER(collector_name) NOT LIKE '%connector%')"
                )
            elif source_key == "import":
                clauses.append(
                    "(LOWER(collector_name) LIKE '%import%' OR LOWER(category) LIKE '%import%')"
                )
            elif source_key == "manual":
                clauses.append(
                    "(LOWER(collector_name) LIKE '%manual%' OR LOWER(acquisition_status) = 'manual')"
                )

        return clauses, params

    # -- write path -----------------------------------------------------

    def insert(self, fields: Dict[str, Any]) -> Dict[str, Any]:
        """Insert a new evidence row from ``fields`` and return the stored record."""
        if not fields.get("case_number") or not fields.get("device_uid"):
            raise ValueError("insert() requires 'case_number' and 'device_uid'")

        columns = [column for column in WRITABLE_COLUMNS if column in fields]
        values = [fields[column] for column in columns]
        placeholders = ", ".join("?" for _ in columns)
        column_list = ", ".join(columns)

        conn = self._connect()
        try:
            cursor = conn.execute(
                f"INSERT INTO evidence ({column_list}) VALUES ({placeholders})",
                values,
            )
            conn.commit()
            evidence_id = cursor.lastrowid
        finally:
            conn.close()

        return self.find_by_id(evidence_id)

    def update(self, evidence_id: int, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Update the row identified by ``evidence_id`` with ``fields`` and return it."""
        columns = [column for column in WRITABLE_COLUMNS if column in fields]
        if not columns:
            return self.find_by_id(evidence_id)

        set_clause = ", ".join(f"{column} = ?" for column in columns)
        values = [fields[column] for column in columns] + [evidence_id]

        conn = self._connect()
        try:
            conn.execute(f"UPDATE evidence SET {set_clause} WHERE id = ?", values)
            conn.commit()
        finally:
            conn.close()

        return self.find_by_id(evidence_id)

    def upsert_many(self, rows: List[Dict[str, Any]]) -> int:
        """Insert or update many evidence rows in a single transaction (Phase 7.6)."""
        if not rows:
            return 0

        conn = self._connect()
        written = 0
        try:
            for fields in rows:
                if not fields.get("case_number") or not fields.get("device_uid"):
                    continue
                path = fields.get("path") or fields.get("destination_path")
                existing = None
                if path:
                    cursor = conn.execute(
                        "SELECT id FROM evidence WHERE case_number = ? AND device_uid = ? AND path = ?",
                        (fields["case_number"], fields["device_uid"], path),
                    )
                    existing = cursor.fetchone()

                columns = [column for column in WRITABLE_COLUMNS if column in fields]
                if existing:
                    set_clause = ", ".join(f"{column} = ?" for column in columns)
                    values = [fields[column] for column in columns] + [existing[0]]
                    conn.execute(f"UPDATE evidence SET {set_clause} WHERE id = ?", values)
                else:
                    placeholders = ", ".join("?" for _ in columns)
                    column_list = ", ".join(columns)
                    conn.execute(
                        f"INSERT INTO evidence ({column_list}) VALUES ({placeholders})",
                        [fields[column] for column in columns],
                    )
                written += 1
            conn.commit()
        finally:
            conn.close()
        return written

    # -- read path --------------------------------------------------------

    def find_by_id(self, evidence_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM evidence WHERE id = ?", (evidence_id,)).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def find_by_case_and_path(self, case_number: str, device_uid: str, path: str) -> Optional[Dict[str, Any]]:
        """Find the existing row for a (case, device, destination path) triple, used for upsert."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM evidence WHERE case_number = ? AND device_uid = ? AND path = ?",
                (case_number, device_uid, path),
            ).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def search(
        self,
        query: str,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        limit: int = 200,
    ) -> List[Dict[str, Any]]:
        """Case-insensitive substring search across filename/path/hash/category/etc.

        Thin wrapper around :meth:`filter` kept as its own method for
        simple call sites and backward compatibility; the Evidence Viewer
        uses :meth:`filter` directly with ``query=`` so search text can be
        AND-combined with category/extension/status/date filters and sort
        in a single query.
        """
        return self.filter(case_number=case_number, device_uid=device_uid, query=query, limit=limit)

    def filter(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        category: Optional[str] = None,
        artifact_type: Optional[str] = None,
        extension: Optional[str] = None,
        collector_name: Optional[str] = None,
        acquisition_status: Optional[str] = None,
        integrity_status: Optional[str] = None,
        bookmark_flag: Optional[bool] = None,
        deleted_flag: Optional[bool] = None,
        recovered_flag: Optional[bool] = None,
        deleted_or_recovered: Optional[bool] = None,
        min_size: Optional[int] = None,
        max_size: Optional[int] = None,
        min_id: Optional[int] = None,
        query: Optional[str] = None,
        hash_query: Optional[str] = None,
        date_column: str = "acquired_time",
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        category_prefix: Optional[str] = None,
        category_prefix_in: Optional[List[str]] = None,
        category_in: Optional[List[str]] = None,
        extension_in: Optional[List[str]] = None,
        path_contains: Optional[str] = None,
        timeline_linked: Optional[bool] = None,
        conversation_linked: Optional[bool] = None,
        parser_ready: Optional[bool] = None,
        acquisition_source: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        order_by: str = _DEFAULT_ORDER_BY,
    ) -> List[Dict[str, Any]]:
        """Flexible, AND-combined search + filter + sort + page over the evidence table.

        All parameters are optional; omitted (``None``) parameters are not
        included in the query. ``query`` performs a case-insensitive
        substring match across filename/path/category/collector/extension/
        hash columns (the same columns :meth:`search` uses); ``hash_query``
        restricts that same kind of match to just ``sha256``/``md5``.
        ``order_by`` is validated against a column whitelist (see
        :meth:`_safe_order_by`) before being interpolated into SQL.
        ``offset`` is pagination-ready: combined with ``limit`` it returns
        one bounded page of rows at a time instead of the caller having to
        load the full result set into memory.
        """
        clauses, params = self._build_where(
            case_number=case_number,
            device_uid=device_uid,
            category=category,
            artifact_type=artifact_type,
            extension=extension,
            collector_name=collector_name,
            acquisition_status=acquisition_status,
            integrity_status=integrity_status,
            bookmark_flag=bookmark_flag,
            deleted_flag=deleted_flag,
            recovered_flag=recovered_flag,
            deleted_or_recovered=deleted_or_recovered,
            min_size=min_size,
            max_size=max_size,
            min_id=min_id,
            query=query,
            hash_query=hash_query,
            date_column=date_column,
            date_from=date_from,
            date_to=date_to,
            category_prefix=category_prefix,
            category_prefix_in=category_prefix_in,
            category_in=category_in,
            extension_in=extension_in,
            path_contains=path_contains,
            timeline_linked=timeline_linked,
            conversation_linked=conversation_linked,
            parser_ready=parser_ready,
            acquisition_source=acquisition_source,
        )

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        safe_order_by = self._safe_order_by(order_by)

        sql = f"SELECT * FROM evidence {where_sql} ORDER BY {safe_order_by}".strip()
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

    def list_by_category(
        self,
        category: str,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        return self.filter(case_number=case_number, device_uid=device_uid, category=category)

    def count_by_category(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
    ) -> Dict[str, int]:
        """Return ``{category: count}`` for the given case/device scope.

        This is the SQL aggregation the Evidence Viewer's category tree is
        built from (``GROUP BY category``) -- it never loads individual
        evidence rows just to tally categories in Python.
        """
        clauses: List[str] = []
        params: List[Any] = []
        if case_number:
            clauses.append("case_number = ?")
            params.append(case_number)
        if device_uid:
            clauses.append("device_uid = ?")
            params.append(device_uid)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT category, COUNT(*) AS count FROM evidence {where_sql} GROUP BY category"

        conn = self._connect()
        try:
            rows = conn.execute(sql, params).fetchall()
            return {(row["category"] or "Uncategorized"): row["count"] for row in rows}
        finally:
            conn.close()

    def list_distinct_device_uids(self, case_number: str) -> List[str]:
        """Distinct ``device_uid`` values that have at least one evidence row for ``case_number``."""
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT DISTINCT device_uid FROM evidence WHERE case_number = ? ORDER BY device_uid",
                (case_number,),
            ).fetchall()
            return [row["device_uid"] for row in rows]
        finally:
            conn.close()

    def list_distinct_extensions(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        limit: int = 50,
    ) -> List[str]:
        clauses: List[str] = ["extension IS NOT NULL", "extension != ''"]
        params: List[Any] = []
        if case_number:
            clauses.append("case_number = ?")
            params.append(case_number)
        if device_uid:
            clauses.append("device_uid = ?")
            params.append(device_uid)
        where_sql = f"WHERE {' AND '.join(clauses)}"
        sql = (
            f"SELECT DISTINCT LOWER(extension) AS extension FROM evidence {where_sql} "
            f"ORDER BY extension LIMIT ?"
        )
        params.append(limit)
        conn = self._connect()
        try:
            rows = conn.execute(sql, params).fetchall()
            return [row["extension"] for row in rows if row["extension"]]
        finally:
            conn.close()

    def count(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        category: Optional[str] = None,
        artifact_type: Optional[str] = None,
        extension: Optional[str] = None,
        collector_name: Optional[str] = None,
        acquisition_status: Optional[str] = None,
        integrity_status: Optional[str] = None,
        bookmark_flag: Optional[bool] = None,
        deleted_flag: Optional[bool] = None,
        recovered_flag: Optional[bool] = None,
        deleted_or_recovered: Optional[bool] = None,
        min_size: Optional[int] = None,
        max_size: Optional[int] = None,
        min_id: Optional[int] = None,
        query: Optional[str] = None,
        hash_query: Optional[str] = None,
        date_column: str = "acquired_time",
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        category_prefix: Optional[str] = None,
        category_prefix_in: Optional[List[str]] = None,
        category_in: Optional[List[str]] = None,
        extension_in: Optional[List[str]] = None,
        path_contains: Optional[str] = None,
        timeline_linked: Optional[bool] = None,
        conversation_linked: Optional[bool] = None,
        parser_ready: Optional[bool] = None,
        acquisition_source: Optional[str] = None,
    ) -> int:
        """Count rows matching the same filter dimensions :meth:`filter` accepts.

        Used both for the plain case/device evidence total and, with the
        rest of the filter kwargs, as the pagination total for "N of M"
        UI labels without ever loading the matching rows themselves.
        """
        clauses, params = self._build_where(
            case_number=case_number,
            device_uid=device_uid,
            category=category,
            artifact_type=artifact_type,
            extension=extension,
            collector_name=collector_name,
            acquisition_status=acquisition_status,
            integrity_status=integrity_status,
            bookmark_flag=bookmark_flag,
            deleted_flag=deleted_flag,
            recovered_flag=recovered_flag,
            deleted_or_recovered=deleted_or_recovered,
            min_size=min_size,
            max_size=max_size,
            min_id=min_id,
            query=query,
            hash_query=hash_query,
            date_column=date_column,
            date_from=date_from,
            date_to=date_to,
            category_prefix=category_prefix,
            category_prefix_in=category_prefix_in,
            category_in=category_in,
            extension_in=extension_in,
            path_contains=path_contains,
            timeline_linked=timeline_linked,
            conversation_linked=conversation_linked,
            parser_ready=parser_ready,
            acquisition_source=acquisition_source,
        )
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT COUNT(*) AS count FROM evidence {where_sql}"

        conn = self._connect()
        try:
            row = conn.execute(sql, params).fetchone()
            return int(row["count"])
        finally:
            conn.close()

    def list_ids(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        order_by: str = _DEFAULT_ORDER_BY,
        **filter_kwargs: Any,
    ) -> List[int]:
        """Return ordered evidence IDs for virtual scrolling (lightweight)."""
        clauses, params = self._build_where(
            case_number=case_number,
            device_uid=device_uid,
            **filter_kwargs,
        )
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        safe_order_by = self._safe_order_by(order_by)
        sql = f"SELECT id FROM evidence {where_sql} ORDER BY {safe_order_by}"

        conn = self._connect()
        try:
            rows = conn.execute(sql, params).fetchall()
            return [int(row["id"]) for row in rows]
        finally:
            conn.close()

    def find_many_by_ids(self, evidence_ids: List[int]) -> Dict[int, Dict[str, Any]]:
        """Batch-fetch evidence rows by primary key."""
        if not evidence_ids:
            return {}
        placeholders = ", ".join("?" for _ in evidence_ids)
        sql = f"SELECT * FROM evidence WHERE id IN ({placeholders})"
        conn = self._connect()
        try:
            rows = conn.execute(sql, evidence_ids).fetchall()
            return {int(row["id"]): dict(row) for row in rows}
        finally:
            conn.close()

    def aggregate_stats(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        **filter_kwargs: Any,
    ) -> Dict[str, Any]:
        """Summary stats for the evidence viewer status bar."""
        clauses, params = self._build_where(
            case_number=case_number,
            device_uid=device_uid,
            **filter_kwargs,
        )
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT
                COUNT(*) AS item_count,
                COALESCE(SUM(size), 0) AS total_bytes,
                SUM(CASE WHEN bookmark_flag = 1 THEN 1 ELSE 0 END) AS bookmarked_count,
                SUM(CASE WHEN recovered_flag = 1 THEN 1 ELSE 0 END) AS recovered_count,
                SUM(CASE WHEN deleted_flag = 1 THEN 1 ELSE 0 END) AS deleted_count,
                SUM(CASE WHEN integrity_status = 'verified' THEN 1 ELSE 0 END) AS hash_verified_count
            FROM evidence {where_sql}
        """
        conn = self._connect()
        try:
            row = conn.execute(sql, params).fetchone()
            payload = dict(row) if row else {}
            parser_ready = self.count(
                case_number=case_number,
                device_uid=device_uid,
                parser_ready=True,
                **{k: v for k, v in filter_kwargs.items() if k != "parser_ready"},
            )
            payload["parser_ready_count"] = parser_ready
            return payload
        finally:
            conn.close()
