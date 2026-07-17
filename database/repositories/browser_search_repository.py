"""Repository for unified cross-browser search queries."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from database.mft_database import MFTDatabase, get_db

_DEFAULT_ORDER_BY = "event_time DESC"


@dataclass
class BrowserSearchFilters:
    case_number: Optional[str] = None
    device_uid: Optional[str] = None
    app_key: Optional[str] = None
    keyword: Optional[str] = None
    artifact_type: Optional[str] = None
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    evidence_id: Optional[int] = None
    profile_id: Optional[int] = None
    domain: Optional[str] = None
    url: Optional[str] = None
    title: Optional[str] = None
    download_filename: Optional[str] = None
    bookmark_name: Optional[str] = None
    extension_name: Optional[str] = None
    cookie_domain: Optional[str] = None


class BrowserSearchRepository:
    """Indexed search SQL over normalized browser artifact tables."""

    _HISTORY_SELECT = """
        SELECT
            h.history_id AS artifact_id,
            'history' AS artifact_type,
            h.case_number,
            h.device_uid,
            h.app_key,
            h.profile_id,
            h.url AS primary_text,
            h.title AS secondary_text,
            h.last_visit_time AS event_time,
            h.evidence_id,
            ba.display_name AS app_display_name,
            bp.profile_name,
            te.timeline_id,
            te.dedup_key AS timeline_dedup_key,
            te.event_type AS timeline_event_type
        FROM browser_history h
        LEFT JOIN browser_apps ba ON ba.app_key = h.app_key
        LEFT JOIN browser_profiles bp ON bp.profile_id = h.profile_id
        LEFT JOIN timeline_events te ON te.dedup_key = (
            'browser:' || h.app_key || ':url_visited:' || h.external_history_id
        )
    """

    _DOWNLOAD_SELECT = """
        SELECT
            d.download_id AS artifact_id,
            'download' AS artifact_type,
            d.case_number,
            d.device_uid,
            d.app_key,
            d.profile_id,
            d.url AS primary_text,
            d.target_path AS secondary_text,
            COALESCE(d.end_time, d.start_time) AS event_time,
            d.evidence_id,
            ba.display_name AS app_display_name,
            bp.profile_name,
            te.timeline_id,
            te.dedup_key AS timeline_dedup_key,
            te.event_type AS timeline_event_type
        FROM browser_downloads d
        LEFT JOIN browser_apps ba ON ba.app_key = d.app_key
        LEFT JOIN browser_profiles bp ON bp.profile_id = d.profile_id
        LEFT JOIN timeline_events te ON te.dedup_key = (
            'browser:' || d.app_key || ':download_completed:' || d.external_download_id
        )
    """

    _BOOKMARK_SELECT = """
        SELECT
            b.bookmark_id AS artifact_id,
            'bookmark' AS artifact_type,
            b.case_number,
            b.device_uid,
            b.app_key,
            b.profile_id,
            b.url AS primary_text,
            b.title AS secondary_text,
            b.date_added AS event_time,
            b.evidence_id,
            ba.display_name AS app_display_name,
            bp.profile_name,
            te.timeline_id,
            te.dedup_key AS timeline_dedup_key,
            te.event_type AS timeline_event_type
        FROM browser_bookmarks b
        LEFT JOIN browser_apps ba ON ba.app_key = b.app_key
        LEFT JOIN browser_profiles bp ON bp.profile_id = b.profile_id
        LEFT JOIN timeline_events te ON te.dedup_key = (
            'browser:' || b.app_key || ':bookmark_created:' || b.external_bookmark_id
        )
    """

    _COOKIE_SELECT = """
        SELECT
            c.cookie_id AS artifact_id,
            'cookie' AS artifact_type,
            c.case_number,
            c.device_uid,
            c.app_key,
            c.profile_id,
            c.host AS primary_text,
            c.name AS secondary_text,
            c.created_time AS event_time,
            c.evidence_id,
            ba.display_name AS app_display_name,
            bp.profile_name,
            NULL AS timeline_id,
            NULL AS timeline_dedup_key,
            NULL AS timeline_event_type
        FROM browser_cookies c
        LEFT JOIN browser_apps ba ON ba.app_key = c.app_key
        LEFT JOIN browser_profiles bp ON bp.profile_id = c.profile_id
    """

    _EXTENSION_SELECT = """
        SELECT
            e.extension_id AS artifact_id,
            'extension' AS artifact_type,
            e.case_number,
            e.device_uid,
            e.app_key,
            e.profile_id,
            e.name AS primary_text,
            e.version AS secondary_text,
            NULL AS event_time,
            e.evidence_id,
            ba.display_name AS app_display_name,
            bp.profile_name,
            NULL AS timeline_id,
            NULL AS timeline_dedup_key,
            NULL AS timeline_event_type
        FROM browser_extensions e
        LEFT JOIN browser_apps ba ON ba.app_key = e.app_key
        LEFT JOIN browser_profiles bp ON bp.profile_id = e.profile_id
    """

    _DOMAIN_SELECT = """
        SELECT
            d.domain_id AS artifact_id,
            'domain' AS artifact_type,
            d.case_number,
            d.device_uid,
            d.app_key,
            d.profile_id,
            d.domain AS primary_text,
            CAST(d.visit_count AS TEXT) AS secondary_text,
            d.last_visit_time AS event_time,
            d.evidence_id,
            ba.display_name AS app_display_name,
            bp.profile_name,
            NULL AS timeline_id,
            NULL AS timeline_dedup_key,
            NULL AS timeline_event_type
        FROM browser_domains d
        LEFT JOIN browser_apps ba ON ba.app_key = d.app_key
        LEFT JOIN browser_profiles bp ON bp.profile_id = d.profile_id
    """

    _NAVIGATION_SELECT = """
        SELECT
            n.navigation_id AS artifact_id,
            'navigation' AS artifact_type,
            n.case_number,
            n.device_uid,
            n.app_key,
            n.profile_id,
            n.url AS primary_text,
            n.title AS secondary_text,
            n.visit_time AS event_time,
            n.evidence_id,
            ba.display_name AS app_display_name,
            bp.profile_name,
            NULL AS timeline_id,
            NULL AS timeline_dedup_key,
            NULL AS timeline_event_type
        FROM browser_navigation n
        LEFT JOIN browser_apps ba ON ba.app_key = n.app_key
        LEFT JOIN browser_profiles bp ON bp.profile_id = n.profile_id
    """

    _SEARCH_SELECT = """
        SELECT
            s.search_id AS artifact_id,
            'search_term' AS artifact_type,
            s.case_number,
            s.device_uid,
            s.app_key,
            s.profile_id,
            s.search_term AS primary_text,
            s.url AS secondary_text,
            s.search_time AS event_time,
            s.evidence_id,
            ba.display_name AS app_display_name,
            bp.profile_name,
            te.timeline_id,
            te.dedup_key AS timeline_dedup_key,
            te.event_type AS timeline_event_type
        FROM browser_search_terms s
        LEFT JOIN browser_apps ba ON ba.app_key = s.app_key
        LEFT JOIN browser_profiles bp ON bp.profile_id = s.profile_id
        LEFT JOIN timeline_events te ON te.dedup_key = (
            'browser:' || s.app_key || ':search_performed:' || s.external_search_id
        )
    """

    _CACHE_SELECT = """
        SELECT
            c.cache_id AS artifact_id,
            'cache' AS artifact_type,
            c.case_number,
            c.device_uid,
            c.app_key,
            c.profile_id,
            c.url AS primary_text,
            c.cache_key AS secondary_text,
            c.last_updated AS event_time,
            c.evidence_id,
            ba.display_name AS app_display_name,
            bp.profile_name,
            NULL AS timeline_id,
            NULL AS timeline_dedup_key,
            NULL AS timeline_event_type
        FROM browser_cache_index c
        LEFT JOIN browser_apps ba ON ba.app_key = c.app_key
        LEFT JOIN browser_profiles bp ON bp.profile_id = c.profile_id
    """

    _AUTOFILL_SELECT = """
        SELECT
            a.autofill_id AS artifact_id,
            'autofill' AS artifact_type,
            a.case_number,
            a.device_uid,
            a.app_key,
            a.profile_id,
            a.field_name AS primary_text,
            CAST(a.use_count AS TEXT) AS secondary_text,
            COALESCE(a.last_used_time, a.created_time) AS event_time,
            a.evidence_id,
            ba.display_name AS app_display_name,
            bp.profile_name,
            NULL AS timeline_id,
            NULL AS timeline_dedup_key,
            NULL AS timeline_event_type
        FROM browser_autofill a
        LEFT JOIN browser_apps ba ON ba.app_key = a.app_key
        LEFT JOIN browser_profiles bp ON bp.profile_id = a.profile_id
    """

    _SESSION_SELECT = """
        SELECT
            s.session_id AS artifact_id,
            'session' AS artifact_type,
            s.case_number,
            s.device_uid,
            s.app_key,
            s.profile_id,
            s.session_type AS primary_text,
            CAST(s.tab_count AS TEXT) AS secondary_text,
            s.started_time AS event_time,
            s.evidence_id,
            ba.display_name AS app_display_name,
            bp.profile_name,
            NULL AS timeline_id,
            NULL AS timeline_dedup_key,
            NULL AS timeline_event_type
        FROM browser_sessions s
        LEFT JOIN browser_apps ba ON ba.app_key = s.app_key
        LEFT JOIN browser_profiles bp ON bp.profile_id = s.profile_id
    """

    _TAB_SELECT = """
        SELECT
            t.tab_id AS artifact_id,
            'tab' AS artifact_type,
            t.case_number,
            t.device_uid,
            t.app_key,
            t.profile_id,
            t.url AS primary_text,
            t.title AS secondary_text,
            t.last_accessed AS event_time,
            t.evidence_id,
            ba.display_name AS app_display_name,
            bp.profile_name,
            NULL AS timeline_id,
            NULL AS timeline_dedup_key,
            NULL AS timeline_event_type
        FROM browser_tabs t
        LEFT JOIN browser_apps ba ON ba.app_key = t.app_key
        LEFT JOIN browser_profiles bp ON bp.profile_id = t.profile_id
    """

    _PERMISSION_SELECT = """
        SELECT
            p.permission_id AS artifact_id,
            'permission' AS artifact_type,
            p.case_number,
            p.device_uid,
            p.app_key,
            p.profile_id,
            p.origin AS primary_text,
            p.permission_type AS secondary_text,
            p.last_updated AS event_time,
            p.evidence_id,
            ba.display_name AS app_display_name,
            bp.profile_name,
            NULL AS timeline_id,
            NULL AS timeline_dedup_key,
            NULL AS timeline_event_type
        FROM browser_permissions p
        LEFT JOIN browser_apps ba ON ba.app_key = p.app_key
        LEFT JOIN browser_profiles bp ON bp.profile_id = p.profile_id
    """

    _STORAGE_SELECT = """
        SELECT
            s.storage_id AS artifact_id,
            'storage' AS artifact_type,
            s.case_number,
            s.device_uid,
            s.app_key,
            s.profile_id,
            s.origin AS primary_text,
            s.storage_type AS secondary_text,
            s.last_updated AS event_time,
            s.evidence_id,
            ba.display_name AS app_display_name,
            bp.profile_name,
            NULL AS timeline_id,
            NULL AS timeline_dedup_key,
            NULL AS timeline_event_type
        FROM browser_storage_metadata s
        LEFT JOIN browser_apps ba ON ba.app_key = s.app_key
        LEFT JOIN browser_profiles bp ON bp.profile_id = s.profile_id
    """

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self) -> sqlite3.Connection:
        return self.db._connect()

    def _build_where(self, filters: BrowserSearchFilters, alias: str = "") -> Tuple[List[str], List[Any]]:
        prefix = f"{alias}." if alias else ""
        clauses: List[str] = []
        params: List[Any] = []
        if filters.case_number:
            clauses.append(f"{prefix}case_number = ?")
            params.append(filters.case_number)
        if filters.device_uid:
            clauses.append(f"{prefix}device_uid = ?")
            params.append(filters.device_uid)
        if filters.app_key:
            clauses.append(f"{prefix}app_key = ?")
            params.append(filters.app_key)
        if filters.evidence_id:
            clauses.append(f"{prefix}evidence_id = ?")
            params.append(filters.evidence_id)
        if filters.profile_id:
            clauses.append(f"{prefix}profile_id = ?")
            params.append(filters.profile_id)
        return clauses, params

    def _specific_filters(self, filters: BrowserSearchFilters) -> Tuple[List[str], List[Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if filters.domain:
            clauses.append("primary_text LIKE ?")
            params.append(f"%{filters.domain}%")
        if filters.url:
            clauses.append("primary_text LIKE ?")
            params.append(f"%{filters.url}%")
        if filters.title:
            clauses.append("secondary_text LIKE ?")
            params.append(f"%{filters.title}%")
        if filters.download_filename:
            clauses.append("(artifact_type = 'download' AND secondary_text LIKE ?)")
            params.append(f"%{filters.download_filename}%")
        if filters.bookmark_name:
            clauses.append("(artifact_type = 'bookmark' AND secondary_text LIKE ?)")
            params.append(f"%{filters.bookmark_name}%")
        if filters.extension_name:
            clauses.append("(artifact_type = 'extension' AND primary_text LIKE ?)")
            params.append(f"%{filters.extension_name}%")
        if filters.cookie_domain:
            clauses.append("(artifact_type = 'cookie' AND primary_text LIKE ?)")
            params.append(f"%{filters.cookie_domain}%")
        return clauses, params

    def _keyword_clause(self, filters: BrowserSearchFilters, columns: Tuple[str, ...]) -> Tuple[str, List[Any]]:
        if not filters.keyword:
            return "", []
        like = f"%{filters.keyword}%"
        parts = " OR ".join(f"{column} LIKE ?" for column in columns)
        return f"({parts})", [like] * len(columns)

    def search(
        self,
        filters: BrowserSearchFilters,
        *,
        limit: int = 50,
        offset: int = 0,
        order_by: str = _DEFAULT_ORDER_BY,
    ) -> List[Dict[str, Any]]:
        selects = []
        artifact_type = (filters.artifact_type or "").lower()
        if not artifact_type or artifact_type == "history":
            selects.append(self._HISTORY_SELECT)
        if not artifact_type or artifact_type == "download":
            selects.append(self._DOWNLOAD_SELECT)
        if not artifact_type or artifact_type == "bookmark":
            selects.append(self._BOOKMARK_SELECT)
        if not artifact_type or artifact_type in ("search_term", "search"):
            selects.append(self._SEARCH_SELECT)
        if not artifact_type or artifact_type == "cookie":
            selects.append(self._COOKIE_SELECT)
        if not artifact_type or artifact_type == "extension":
            selects.append(self._EXTENSION_SELECT)
        if not artifact_type or artifact_type == "domain":
            selects.append(self._DOMAIN_SELECT)
        if not artifact_type or artifact_type == "navigation":
            selects.append(self._NAVIGATION_SELECT)
        if not artifact_type or artifact_type == "cache":
            selects.append(self._CACHE_SELECT)
        if not artifact_type or artifact_type == "autofill":
            selects.append(self._AUTOFILL_SELECT)
        if not artifact_type or artifact_type == "session":
            selects.append(self._SESSION_SELECT)
        if not artifact_type or artifact_type == "tab":
            selects.append(self._TAB_SELECT)
        if not artifact_type or artifact_type == "permission":
            selects.append(self._PERMISSION_SELECT)
        if not artifact_type or artifact_type == "storage":
            selects.append(self._STORAGE_SELECT)
        if not selects:
            return []

        union_sql = " UNION ALL ".join(selects)
        clauses, params = self._build_where(filters)
        keyword_sql, keyword_params = self._keyword_clause(filters, ("primary_text", "secondary_text"))
        if keyword_sql:
            clauses.append(keyword_sql)
            params.extend(keyword_params)
        specific_sql, specific_params = self._specific_filters(filters)
        clauses.extend(specific_sql)
        params.extend(specific_params)
        if filters.date_from:
            clauses.append("event_time >= ?")
            params.append(filters.date_from)
        if filters.date_to:
            clauses.append("event_time <= ?")
            params.append(filters.date_to)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM ({union_sql}) AS browser_hits {where} ORDER BY {order_by} LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        conn = self._connect()
        try:
            rows = conn.execute(sql, params).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def count(self, filters: BrowserSearchFilters) -> int:
        selects = [
            self._HISTORY_SELECT,
            self._DOWNLOAD_SELECT,
            self._BOOKMARK_SELECT,
            self._SEARCH_SELECT,
            self._COOKIE_SELECT,
            self._EXTENSION_SELECT,
            self._DOMAIN_SELECT,
            self._NAVIGATION_SELECT,
            self._CACHE_SELECT,
            self._AUTOFILL_SELECT,
            self._SESSION_SELECT,
            self._TAB_SELECT,
            self._PERMISSION_SELECT,
            self._STORAGE_SELECT,
        ]
        union_sql = " UNION ALL ".join(selects)
        clauses, params = self._build_where(filters)
        keyword_sql, keyword_params = self._keyword_clause(filters, ("primary_text", "secondary_text"))
        if keyword_sql:
            clauses.append(keyword_sql)
            params.extend(keyword_params)
        specific_sql, specific_params = self._specific_filters(filters)
        clauses.extend(specific_sql)
        params.extend(specific_params)
        if filters.artifact_type:
            clauses.append("artifact_type = ?")
            params.append(filters.artifact_type.lower())
        if filters.date_from:
            clauses.append("event_time >= ?")
            params.append(filters.date_from)
        if filters.date_to:
            clauses.append("event_time <= ?")
            params.append(filters.date_to)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT COUNT(*) AS total FROM ({union_sql}) AS browser_hits {where}"
        conn = self._connect()
        try:
            row = conn.execute(sql, params).fetchone()
            return int(row["total"])
        finally:
            conn.close()
