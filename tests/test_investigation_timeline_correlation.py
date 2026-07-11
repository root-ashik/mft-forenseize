"""Phase 7.4: TimelineCorrelation tests.

Covers ``find_event_clusters()`` with synthetic same-window/different-window/
single-domain events, and ``events_near()`` for a reference timestamp.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.investigation.timeline_correlation import TimelineCorrelation
from database.mft_database import MFTDatabase
from database.repositories.timeline_repository import TimelineRepository


def _event(
    case_number: str,
    device_uid: str,
    *,
    timestamp: str,
    source: str,
    event_type: str,
    dedup_key: str,
    title: str = "Event",
) -> dict:
    return {
        "case_number": case_number,
        "device_uid": device_uid,
        "event_timestamp_utc": timestamp,
        "source": source,
        "event_type": event_type,
        "title": title,
        "dedup_key": dedup_key,
        "created_at": timestamp,
    }


class TimelineCorrelationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "investigation_timeline.db")
        MFTDatabase(self.db_path)
        self.case_number = "CASE-INV-TIME"
        self.device_uid = "DEV-INV-TIME"
        self.timeline_repo = TimelineRepository(self.db_path)
        self.correlation = TimelineCorrelation(self.db_path)

    def _insert(self, **kwargs) -> None:
        self.timeline_repo.insert_event(_event(self.case_number, self.device_uid, **kwargs))

    def test_find_event_clusters_returns_cross_domain_bursts_within_window(self) -> None:
        self._insert(
            timestamp="2024-01-01 10:00:00",
            source="system",
            event_type="wifi_connected",
            dedup_key="system:wifi:1",
            title="Wi-Fi connected",
        )
        self._insert(
            timestamp="2024-01-01 10:02:00",
            source="browser",
            event_type="download_detected",
            dedup_key="browser:download:1",
            title="Download detected",
        )

        clusters = self.correlation.find_event_clusters(self.case_number, self.device_uid, window_minutes=5)
        self.assertEqual(len(clusters), 1)
        self.assertEqual(set(clusters[0].domains), {"browser", "system"})
        self.assertEqual(clusters[0].event_count, 2)

    def test_single_domain_events_do_not_form_a_cluster(self) -> None:
        self._insert(
            timestamp="2024-01-01 10:00:00",
            source="messaging",
            event_type="message_sent",
            dedup_key="messaging:msg:1",
        )
        self._insert(
            timestamp="2024-01-01 10:01:00",
            source="messaging",
            event_type="message_sent",
            dedup_key="messaging:msg:2",
        )

        clusters = self.correlation.find_event_clusters(self.case_number, self.device_uid, window_minutes=5)
        self.assertEqual(clusters, [])

    def test_events_outside_window_split_into_separate_clusters(self) -> None:
        self._insert(
            timestamp="2024-01-01 10:00:00",
            source="system",
            event_type="wifi_connected",
            dedup_key="system:wifi:early",
        )
        self._insert(
            timestamp="2024-01-01 10:01:00",
            source="browser",
            event_type="download_detected",
            dedup_key="browser:download:early",
        )
        self._insert(
            timestamp="2024-01-01 11:00:00",
            source="system",
            event_type="wifi_disconnected",
            dedup_key="system:wifi:late",
        )
        self._insert(
            timestamp="2024-01-01 11:02:00",
            source="acquisition",
            event_type="evidence_acquired",
            dedup_key="acquisition:late",
        )

        clusters = self.correlation.find_event_clusters(self.case_number, self.device_uid, window_minutes=5)
        self.assertEqual(len(clusters), 2)

    def test_events_near_returns_events_within_window_of_reference(self) -> None:
        self._insert(
            timestamp="2024-01-01 10:00:00",
            source="system",
            event_type="wifi_connected",
            dedup_key="system:wifi:near",
        )
        self._insert(
            timestamp="2024-01-01 10:03:00",
            source="browser",
            event_type="download_detected",
            dedup_key="browser:download:near",
        )
        self._insert(
            timestamp="2024-01-01 12:00:00",
            source="messaging",
            event_type="message_sent",
            dedup_key="messaging:msg:far",
        )

        nearby = self.correlation.events_near(
            self.case_number, self.device_uid, "2024-01-01 10:01:00", window_minutes=5
        )
        dedup_keys = {row["dedup_key"] for row in nearby}
        self.assertIn("system:wifi:near", dedup_keys)
        self.assertIn("browser:download:near", dedup_keys)
        self.assertNotIn("messaging:msg:far", dedup_keys)

    def test_events_near_with_unparseable_timestamp_returns_empty(self) -> None:
        self._insert(
            timestamp="2024-01-01 10:00:00",
            source="system",
            event_type="wifi_connected",
            dedup_key="system:wifi:only",
        )
        self.assertEqual(
            self.correlation.events_near(self.case_number, self.device_uid, "not-a-timestamp"),
            [],
        )

    def test_empty_case_yields_no_clusters(self) -> None:
        self.assertEqual(self.correlation.find_event_clusters("NO-SUCH-CASE"), [])


if __name__ == "__main__":
    unittest.main()
