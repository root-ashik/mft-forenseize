"""SQL for cross-browser correlation queries (Phase 7.2)."""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional

from database.mft_database import MFTDatabase, get_db


class BrowserCorrelationRepository:
    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self) -> sqlite3.Connection:
        return self.db._connect()

    def _scope(self, case_number: str, device_uid: Optional[str]) -> tuple[str, List[Any]]:
        clauses = ["case_number = ?"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append("device_uid = ?")
            params.append(device_uid)
        return " AND ".join(clauses), params

    def urls_visited_in_multiple_browsers(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        scope, params = self._scope(case_number, device_uid)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT LOWER(url) AS url, GROUP_CONCAT(DISTINCT app_key) AS browsers, COUNT(DISTINCT app_key) AS browser_count, SUM(visit_count) AS total_visits
                FROM browser_history
                WHERE {scope}
                GROUP BY LOWER(url)
                HAVING browser_count > 1
                ORDER BY total_visits DESC
                """,
                params,
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def repeated_searches(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        scope, params = self._scope(case_number, device_uid)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT LOWER(search_term) AS search_term, COUNT(*) AS occurrences, GROUP_CONCAT(DISTINCT app_key) AS browsers
                FROM browser_search_terms
                WHERE {scope}
                GROUP BY LOWER(search_term)
                HAVING occurrences > 1
                ORDER BY occurrences DESC
                """,
                params,
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def duplicate_bookmarks(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        scope, params = self._scope(case_number, device_uid)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT COALESCE(LOWER(url), LOWER(title)) AS bookmark_key, COUNT(*) AS occurrences, GROUP_CONCAT(DISTINCT app_key) AS browsers
                FROM browser_bookmarks
                WHERE {scope} AND (url IS NOT NULL OR title IS NOT NULL)
                GROUP BY bookmark_key
                HAVING occurrences > 1
                ORDER BY occurrences DESC
                """,
                params,
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def common_domains(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        scope, params = self._scope(case_number, device_uid)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT domain, COUNT(DISTINCT app_key) AS browser_count, SUM(visit_count) AS total_visits, GROUP_CONCAT(DISTINCT app_key) AS browsers
                FROM browser_domains
                WHERE {scope}
                GROUP BY domain
                HAVING browser_count > 1
                ORDER BY total_visits DESC
                """,
                params,
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def merged_browsing_history(self, case_number: str, device_uid: Optional[str] = None, *, limit: int = 500) -> List[Dict[str, Any]]:
        scope, params = self._scope(case_number, device_uid)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT 'history' AS source_type, app_key, url, title, last_visit_time AS event_time, visit_count
                FROM browser_history
                WHERE {scope}
                UNION ALL
                SELECT 'navigation' AS source_type, app_key, url, title, visit_time AS event_time, 1 AS visit_count
                FROM browser_navigation
                WHERE {scope}
                ORDER BY event_time DESC
                LIMIT ?
                """,
                (*params, *params, limit),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def visited_domain_frequency(self, case_number: str, device_uid: Optional[str] = None, *, limit: int = 50) -> List[Dict[str, Any]]:
        scope, params = self._scope(case_number, device_uid)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT domain, SUM(visit_count) AS total_visits, SUM(typed_count) AS typed_visits, COUNT(DISTINCT app_key) AS browser_count
                FROM browser_domains
                WHERE {scope}
                GROUP BY domain
                ORDER BY total_visits DESC
                LIMIT ?
                """,
                (*params, limit),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def cross_browser_activity_timeline(self, case_number: str, device_uid: Optional[str] = None, *, limit: int = 200) -> List[Dict[str, Any]]:
        scope, params = self._scope(case_number, device_uid)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT collector_name AS app_key, event_type, title, description, event_timestamp_utc, dedup_key
                FROM timeline_events
                WHERE {scope} AND source = 'browser'
                ORDER BY event_timestamp_utc DESC
                LIMIT ?
                """,
                (*params, limit),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def browser_usage(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        scope, params = self._scope(case_number, device_uid)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT app_key,
                       (SELECT COUNT(*) FROM browser_history h WHERE h.case_number = browser_history.case_number AND h.device_uid = browser_history.device_uid AND h.app_key = browser_history.app_key) AS history_count,
                       (SELECT COUNT(*) FROM browser_downloads d WHERE d.case_number = browser_history.case_number AND d.device_uid = browser_history.device_uid AND d.app_key = browser_history.app_key) AS download_count,
                       (SELECT COUNT(*) FROM browser_bookmarks b WHERE b.case_number = browser_history.case_number AND b.device_uid = browser_history.device_uid AND b.app_key = browser_history.app_key) AS bookmark_count
                FROM browser_history
                WHERE {scope}
                GROUP BY app_key
                ORDER BY history_count DESC
                """,
                params,
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def top_downloads(self, case_number: str, device_uid: Optional[str] = None, *, limit: int = 20) -> List[Dict[str, Any]]:
        scope, params = self._scope(case_number, device_uid)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT app_key, url, target_path, start_time, state, total_bytes
                FROM browser_downloads
                WHERE {scope}
                ORDER BY COALESCE(total_bytes, 0) DESC, start_time DESC
                LIMIT ?
                """,
                (*params, limit),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def session_statistics(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        scope, params = self._scope(case_number, device_uid)
        conn = self._connect()
        try:
            row = conn.execute(
                f"""
                SELECT COUNT(*) AS session_count, AVG(tab_count) AS avg_tabs, MAX(tab_count) AS max_tabs
                FROM browser_sessions
                WHERE {scope}
                """,
                params,
            ).fetchone()
            return dict(row) if row else {"session_count": 0, "avg_tabs": 0, "max_tabs": 0}
        finally:
            conn.close()

    def extension_inventory(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        scope, params = self._scope(case_number, device_uid)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT app_key, name, version, enabled_flag, COUNT(*) AS install_count
                FROM browser_extensions
                WHERE {scope}
                GROUP BY app_key, name, version, enabled_flag
                ORDER BY name
                """,
                params,
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()
