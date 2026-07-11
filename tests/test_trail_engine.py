"""Phase 7.5: AndroidForensicTrailEngine facade smoke test."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.trail.bootstrap import create_trail_engine
from database.mft_database import MFTDatabase
from database.repositories.timeline_repository import TimelineRepository


class AndroidForensicTrailEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "trail_engine.db")
        MFTDatabase(self.db_path)
        self.engine = create_trail_engine(self.db_path)
        self.case_number = "CASE-TRAIL-ENGINE"
        self.device_uid = "DEV-TRAIL-ENGINE"

    def test_facade_wires_all_subsystems(self) -> None:
        engine = create_trail_engine(self.db_path)
        self.assertIsNotNone(engine.builder)
        self.assertIsNotNone(engine.correlation)
        self.assertIsNotNone(engine.search)
        self.assertIsNotNone(engine.analytics)
        self.assertIsNotNone(engine.repository)

    def test_end_to_end_build_search_analytics(self) -> None:
        timeline = TimelineRepository(self.db_path)
        timeline.insert_event(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "event_timestamp_utc": "2024-01-01 08:00:00",
                "source": "messaging",
                "event_type": "message_sent",
                "title": "Hello",
                "dedup_key": "m:1",
                "created_at": "2024-01-01 08:00:00",
            }
        )
        timeline.insert_event(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "event_timestamp_utc": "2024-01-01 08:01:00",
                "source": "messaging",
                "event_type": "attachment_sent",
                "title": "Photo",
                "dedup_key": "m:2",
                "created_at": "2024-01-01 08:01:00",
            }
        )

        build = self.engine.build_trails(self.case_number, self.device_uid)
        self.assertEqual(build["trails_total"], 1)

        page = self.engine.search.search({"case_number": self.case_number, "trail_type": "communication"})
        self.assertEqual(page.total, 1)

        summary = self.engine.analytics.communication_activity(self.case_number, self.device_uid)
        self.assertEqual(summary["trail_count"], 1)

        trail = self.engine.get_trail(page.results[0].trail_id)
        self.assertIsNotNone(trail)
        self.assertEqual(len(trail.steps), 2)


if __name__ == "__main__":
    unittest.main()
