"""Cross-browser correlation engine (Phase 7.2)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from database.repositories.browser_correlation_repository import BrowserCorrelationRepository


class BrowserCorrelationEngine:
    """Correlate browser artifacts across all supported browsers for one case/device."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.repository = BrowserCorrelationRepository(db_path)

    def summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "urls_visited_in_multiple_browsers": self.urls_visited_in_multiple_browsers(case_number, device_uid),
            "repeated_searches": self.repeated_searches(case_number, device_uid),
            "duplicate_bookmarks": self.duplicate_bookmarks(case_number, device_uid),
            "common_domains": self.common_domains(case_number, device_uid),
            "merged_browsing_history": self.merged_browsing_history(case_number, device_uid),
            "visited_domain_frequency": self.visited_domain_frequency(case_number, device_uid),
            "cross_browser_activity_timeline": self.cross_browser_activity_timeline(case_number, device_uid),
        }

    def urls_visited_in_multiple_browsers(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.urls_visited_in_multiple_browsers(case_number, device_uid)

    def repeated_searches(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.repeated_searches(case_number, device_uid)

    def duplicate_bookmarks(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.duplicate_bookmarks(case_number, device_uid)

    def common_domains(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.common_domains(case_number, device_uid)

    def merged_browsing_history(self, case_number: str, device_uid: Optional[str] = None, *, limit: int = 500) -> List[Dict[str, Any]]:
        return self.repository.merged_browsing_history(case_number, device_uid, limit=limit)

    def visited_domain_frequency(self, case_number: str, device_uid: Optional[str] = None, *, limit: int = 50) -> List[Dict[str, Any]]:
        return self.repository.visited_domain_frequency(case_number, device_uid, limit=limit)

    def cross_browser_activity_timeline(self, case_number: str, device_uid: Optional[str] = None, *, limit: int = 200) -> List[Dict[str, Any]]:
        return self.repository.cross_browser_activity_timeline(case_number, device_uid, limit=limit)
