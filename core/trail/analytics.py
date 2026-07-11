"""Trail analytics facade (Phase 7.5).

All aggregations are repository-backed -- no hardcoded values.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from database.repositories.trail_repository import TrailRepository


class TrailAnalytics:
    """Analytics over reconstructed forensic trails."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.repository = TrailRepository(db_path)

    def trail_summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        by_type = self.repository.count_by_trail_type(case_number, device_uid)
        total = sum(row.get("trail_count", 0) for row in by_type)
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "total_trails": total,
            "by_trail_type": by_type,
            "activity_frequency": self.activity_frequency(case_number, device_uid),
            "application_usage": self.application_usage(case_number, device_uid),
        }

    def activity_frequency(self, case_number: str, device_uid: Optional[str] = None) -> list:
        return self.repository.activity_frequency(case_number, device_uid)

    def application_usage(self, case_number: str, device_uid: Optional[str] = None) -> list:
        return self.repository.application_usage(case_number, device_uid)

    def communication_activity(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        return self.repository.trails_by_type_summary(case_number, device_uid, "communication")

    def download_activity(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        return self.repository.trails_by_type_summary(case_number, device_uid, "download")

    def browser_activity(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        return self.repository.trails_by_type_summary(case_number, device_uid, "browser")

    def system_activity(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        network = self.repository.trails_by_type_summary(case_number, device_uid, "network")
        installation = self.repository.trails_by_type_summary(case_number, device_uid, "installation")
        return {"network": network, "installation": installation}

    def device_activity(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        return self.repository.trails_by_type_summary(case_number, device_uid, "device")

    def summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        return self.trail_summary(case_number, device_uid)
