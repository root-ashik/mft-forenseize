"""Phase 7.5: TrailBuilder tests -- clustering, confidence, deduplication."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.trail.bootstrap import create_trail_engine
from database.mft_database import MFTDatabase
from database.repositories.timeline_repository import TimelineRepository
from database.repositories.trail_repository import TrailRepository


def _insert_event(repo: TimelineRepository, case: str, device: str, ts: str, source: str, event_type: str, dedup: str) -> None:
    repo.insert_event(
        {
            "case_number": case,
            "device_uid": device,
            "event_timestamp_utc": ts,
            "source": source,
            "event_type": event_type,
            "title": event_type.replace("_", " ").title(),
            "dedup_key": dedup,
            "created_at": ts,
        }
    )


class TrailBuilderTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "trail_builder.db")
        MFTDatabase(self.db_path)
        self.case_number = "CASE-TRAIL-1"
        self.device_uid = "DEV-TRAIL-1"
        self.timeline = TimelineRepository(self.db_path)
        self.engine = create_trail_engine(self.db_path)

    def test_builds_cross_framework_activity_cluster(self) -> None:
        _insert_event(self.timeline, self.case_number, self.device_uid, "2024-01-01 09:01:00", "browser", "search_performed", "b:search:1")
        _insert_event(self.timeline, self.case_number, self.device_uid, "2024-01-01 09:02:00", "browser", "url_visited", "b:visit:1")
        _insert_event(self.timeline, self.case_number, self.device_uid, "2024-01-01 09:03:00", "browser", "download_completed", "b:dl:1")
        _insert_event(self.timeline, self.case_number, self.device_uid, "2024-01-01 09:04:00", "system", "file_created", "s:file:1")
        _insert_event(self.timeline, self.case_number, self.device_uid, "2024-01-01 09:05:00", "system", "application_installed", "s:app:1")
        _insert_event(self.timeline, self.case_number, self.device_uid, "2024-01-01 09:07:00", "messaging", "message_sent", "m:msg:1")

        result = self.engine.build_trails(self.case_number, self.device_uid, window_minutes=10)
        self.assertEqual(result["trails_total"], 1)

        trails = TrailRepository(self.db_path).filter_trails(case_number=self.case_number, device_uid=self.device_uid)
        self.assertEqual(len(trails), 1)
        trail = trails[0]
        self.assertGreater(trail["confidence_score"], 0.0)
        steps = TrailRepository(self.db_path).list_steps(trail["trail_id"])
        self.assertEqual(len(steps), 6)
        step_types = [step["step_type"] for step in steps]
        self.assertIn("search", step_types)
        self.assertIn("visit", step_types)
        self.assertIn("download", step_types)
        self.assertIn("message", step_types)

    def test_rebuild_does_not_duplicate_trails(self) -> None:
        _insert_event(self.timeline, self.case_number, self.device_uid, "2024-01-01 10:00:00", "system", "wifi_connected", "s:wifi:1")
        _insert_event(self.timeline, self.case_number, self.device_uid, "2024-01-01 10:01:00", "browser", "url_visited", "b:visit:2")

        self.engine.build_trails(self.case_number, self.device_uid)
        self.engine.build_trails(self.case_number, self.device_uid)
        self.engine.build_trails(self.case_number, self.device_uid)

        trails = TrailRepository(self.db_path).filter_trails(case_number=self.case_number, device_uid=self.device_uid)
        self.assertEqual(len(trails), 1)

    def test_isolated_events_do_not_form_trails(self) -> None:
        _insert_event(self.timeline, self.case_number, self.device_uid, "2024-01-01 11:00:00", "messaging", "message_sent", "m:single:1")
        result = self.engine.build_trails(self.case_number, self.device_uid)
        self.assertEqual(result["trails_total"], 0)


if __name__ == "__main__":
    unittest.main()
