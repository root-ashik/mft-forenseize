"""Phase 7.5: TrailSearch and TrailAnalytics tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.trail.analytics import TrailAnalytics
from core.trail.search import TrailSearch
from database.mft_database import MFTDatabase
from database.repositories.trail_repository import TrailRepository


class TrailSearchAnalyticsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "trail_search.db")
        MFTDatabase(self.db_path)
        self.case_number = "CASE-TRAIL-SEARCH"
        self.device_uid = "DEV-TRAIL-SEARCH"
        self.repo = TrailRepository(self.db_path)
        self.search = TrailSearch(self.db_path)
        self.analytics = TrailAnalytics(self.db_path)

        row, _ = self.repo.upsert_trail(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "trail_type": "browser",
                "external_trail_id": "browser:2024-01-01:2024-01-01:abc",
                "start_time": "2024-01-01 09:00:00",
                "end_time": "2024-01-01 09:10:00",
                "primary_application": "chrome",
                "related_applications": json.dumps(["whatsapp"]),
                "confidence_score": 0.85,
                "evidence_count": 2,
                "metadata_json": json.dumps({"ssid": "HomeWifi"}),
                "created_at": "2024-01-01 09:00:00",
            }
        )
        self.repo.replace_trail_steps(
            row["trail_id"],
            [
                {
                    "step_type": "search",
                    "step_time": "2024-01-01 09:00:00",
                    "title": "Search performed",
                    "description": "https://example.com/report.pdf",
                    "source_domain": "browser",
                    "created_at": "2024-01-01 09:00:00",
                }
            ],
        )

    def test_search_by_trail_type_and_confidence(self) -> None:
        page = self.search.search(
            {"case_number": self.case_number, "trail_type": "browser", "min_confidence": 0.8},
            limit=10,
        )
        self.assertEqual(page.total, 1)
        self.assertEqual(page.results[0].trail_type, "browser")

    def test_search_by_browser_url_keyword(self) -> None:
        page = self.search.search(
            {"case_number": self.case_number, "browser_url": "example.com"},
            limit=10,
        )
        self.assertEqual(page.total, 1)

    def test_trail_summary_and_activity_analytics(self) -> None:
        summary = self.analytics.trail_summary(self.case_number, self.device_uid)
        self.assertEqual(summary["total_trails"], 1)
        self.assertEqual(summary["by_trail_type"][0]["trail_type"], "browser")
        browser = self.analytics.browser_activity(self.case_number, self.device_uid)
        self.assertEqual(browser["trail_count"], 1)


if __name__ == "__main__":
    unittest.main()
