"""Browser analytics APIs (Phase 7.2)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.browser.correlation import BrowserCorrelationEngine
from database.repositories.browser_correlation_repository import BrowserCorrelationRepository


class BrowserAnalytics:
    """Cross-browser analytics over normalized browser tables."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.repository = BrowserCorrelationRepository(db_path)
        self.correlation = BrowserCorrelationEngine(db_path)

    def summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "browser_usage": self.browser_usage(case_number, device_uid),
            "most_visited_domains": self.most_visited_domains(case_number, device_uid),
            "most_searched_domains": self.most_searched_domains(case_number, device_uid),
            "top_downloads": self.top_downloads(case_number, device_uid),
            "session_statistics": self.session_statistics(case_number, device_uid),
            "extension_inventory": self.extension_inventory(case_number, device_uid),
            "cross_browser_overlap": self.cross_browser_overlap(case_number, device_uid),
        }

    def browser_usage(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.browser_usage(case_number, device_uid)

    def most_visited_domains(self, case_number: str, device_uid: Optional[str] = None, *, limit: int = 20) -> List[Dict[str, Any]]:
        return self.repository.visited_domain_frequency(case_number, device_uid, limit=limit)

    def most_searched_domains(self, case_number: str, device_uid: Optional[str] = None, *, limit: int = 20) -> List[Dict[str, Any]]:
        scope_clauses = ["case_number = ?"]
        params: List[Any] = [case_number]
        if device_uid:
            scope_clauses.append("device_uid = ?")
            params.append(device_uid)
        scope = " AND ".join(scope_clauses)
        conn = self.repository._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT json_extract(metadata_json, '$.search_engine') AS search_engine, COUNT(*) AS search_count
                FROM browser_search_terms
                WHERE {scope} AND metadata_json IS NOT NULL
                GROUP BY search_engine
                HAVING search_engine IS NOT NULL
                ORDER BY search_count DESC
                LIMIT ?
                """,
                (*params, limit),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def top_downloads(self, case_number: str, device_uid: Optional[str] = None, *, limit: int = 20) -> List[Dict[str, Any]]:
        return self.repository.top_downloads(case_number, device_uid, limit=limit)

    def browsing_duration(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        stats = self.repository.session_statistics(case_number, device_uid)
        return {
            "session_count": stats.get("session_count", 0),
            "average_tabs": stats.get("avg_tabs", 0),
            "max_tabs": stats.get("max_tabs", 0),
        }

    def session_statistics(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        return self.repository.session_statistics(case_number, device_uid)

    def extension_inventory(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.extension_inventory(case_number, device_uid)

    def cross_browser_overlap(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        return {
            "shared_urls": self.correlation.urls_visited_in_multiple_browsers(case_number, device_uid),
            "shared_domains": self.correlation.common_domains(case_number, device_uid),
            "duplicate_bookmarks": self.correlation.duplicate_bookmarks(case_number, device_uid),
            "repeated_searches": self.correlation.repeated_searches(case_number, device_uid),
        }
