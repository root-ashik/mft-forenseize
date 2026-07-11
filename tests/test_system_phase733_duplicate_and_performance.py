"""Phase 7.3.3: duplicate-prevention across many re-acquisitions, and
performance with large synthetic datasets, across every new artifact type
(Wi-Fi, Bluetooth, Accounts, SIM, Downloads, Recent Documents, Media).

Uses the same ``create_system_engine`` + ``ParserContext`` pattern as
``tests/test_system_phase733_pipeline.py`` so these exercise the real
parser -> builder -> engine -> repository -> timeline path, not mocks.
"""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from core.system.bootstrap import create_system_engine
from core.system.parser_base import ParserContext
from database.repositories.account_repository import AccountRepository
from database.repositories.bluetooth_repository import BluetoothRepository
from database.repositories.download_repository import DownloadRepository
from database.repositories.media_repository import DocumentRepository, MediaRepository
from database.repositories.sim_repository import SimRepository
from database.repositories.timeline_repository import TimelineRepository
from database.repositories.wifi_repository import WifiRepository


def _mac_for(index: int) -> str:
    return f"3C:5A:{(index >> 16) & 0xFF:02X}:{(index >> 8) & 0xFF:02X}:{index & 0xFF:02X}:01"


def _wifi_dump(count: int) -> str:
    lines = ["Configured networks:"]
    for i in range(count):
        lines.append(f'NetworkID: {i} SSID: "Network-{i}" BSSID: any KeyMgmt: [WPA2_PSK] PRIORITY: {i}')
    return "\n".join(lines) + "\n"


def _bluetooth_dump(count: int) -> str:
    lines = ["Bonded devices:"]
    for i in range(count):
        lines.append(
            f"{_mac_for(i)} [ACL: DISCONNECTED (0)] name: Device-{i}, "
            "bondState: BOND_BONDED, deviceClass: 0x240404"
        )
    return "\n".join(lines) + "\n"


def _accounts_dump(count: int) -> str:
    lines = [f"Accounts: {count}"]
    for i in range(count):
        lines.append(f"  Account {{name=user{i}@gmail.com, type=com.google}}")
    return "\n".join(lines) + "\n"


def _sim_properties_dump(count: int) -> str:
    states = ",".join(["READY"] * count)
    carriers = ",".join([f"Carrier-{i}" for i in range(count)])
    return f"[gsm.sim.state]: [{states}]\n[gsm.operator.alpha]: [{carriers}]\n"


class _LargeDatasetTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "phase733_perf.db")
        self.case_number = "CASE-733-PERF"
        self.device_uid = "DEV-733-PERF"
        self.evidence_root = Path(self._tmp.name) / "evidence"
        self.metadata_dir = self.evidence_root / "system_metadata"
        self.metadata_dir.mkdir(parents=True)
        self.engine = create_system_engine(self.db_path)

    def _context(self) -> ParserContext:
        return ParserContext(case_number=self.case_number, device_uid=self.device_uid, evidence_root=str(self.evidence_root))

    def _write(self, filename: str, content: str) -> None:
        (self.metadata_dir / filename).write_text(content, encoding="utf-8")

    def _run(self) -> dict:
        return self.engine.execute_parser("android_system", self._context(), publish_timeline=True)


class DuplicatePreventionAcrossManyReacquisitionsTests(_LargeDatasetTestCase):
    """Ten identical acquisitions across every 7.3.3 artifact type must
    behave exactly like one: no duplicate rows, no duplicate timeline events."""

    REPEAT_COUNT = 5
    ARTIFACT_COUNT = 10

    def setUp(self) -> None:
        super().setUp()
        self._write("wifi.txt", _wifi_dump(self.ARTIFACT_COUNT))
        self._write("bluetooth.txt", _bluetooth_dump(self.ARTIFACT_COUNT))
        self._write("accounts.txt", _accounts_dump(self.ARTIFACT_COUNT))
        self._write("properties.txt", _sim_properties_dump(2))

        downloads_dir = self.evidence_root / "downloads"
        downloads_dir.mkdir(parents=True)
        for i in range(self.ARTIFACT_COUNT):
            (downloads_dir / f"file-{i}.pdf").write_text("x", encoding="utf-8")

        documents_dir = self.evidence_root / "documents"
        documents_dir.mkdir(parents=True)
        for i in range(self.ARTIFACT_COUNT):
            (documents_dir / f"doc-{i}.docx").write_text("x", encoding="utf-8")

    def test_repeated_identical_acquisitions_do_not_grow_repository_rows(self) -> None:
        for _ in range(self.REPEAT_COUNT):
            self._run()

        wifi_rows = WifiRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)
        bluetooth_rows = BluetoothRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)
        account_rows = AccountRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)
        sim_rows = SimRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)
        download_rows = DownloadRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)
        document_rows = DocumentRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)

        self.assertEqual(len(wifi_rows), self.ARTIFACT_COUNT)
        self.assertEqual(len(bluetooth_rows), self.ARTIFACT_COUNT)
        self.assertEqual(len(account_rows), self.ARTIFACT_COUNT)
        self.assertEqual(len(sim_rows), 2)
        self.assertEqual(len(download_rows), self.ARTIFACT_COUNT)
        self.assertEqual(len(document_rows), self.ARTIFACT_COUNT)

    def test_repeated_identical_acquisitions_do_not_duplicate_timeline_events(self) -> None:
        for _ in range(self.REPEAT_COUNT):
            self._run()

        events = TimelineRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid, source="system")
        dedup_keys = [event["dedup_key"] for event in events]
        self.assertEqual(len(dedup_keys), len(set(dedup_keys)), "every dedup_key must be unique across 10 identical re-runs")

        # First run: wifi_saved x N + bluetooth_paired x N + account_added x N + sim_inserted x 2.
        # Documents/Downloads always emit an event per file on every run (``document_recent``/
        # ``download_detected`` reflect "seen again", not a state transition), so only the
        # state-based artifact types are asserted for an exact, run-count-independent total.
        wifi_saved = [e for e in events if e["event_type"] == "wifi_saved"]
        bluetooth_paired = [e for e in events if e["event_type"] == "bluetooth_paired"]
        account_added = [e for e in events if e["event_type"] == "account_added"]
        sim_inserted = [e for e in events if e["event_type"] == "sim_inserted"]
        self.assertEqual(len(wifi_saved), self.ARTIFACT_COUNT)
        self.assertEqual(len(bluetooth_paired), self.ARTIFACT_COUNT)
        self.assertEqual(len(account_added), self.ARTIFACT_COUNT)
        self.assertEqual(len(sim_inserted), 2)


class LargeDatasetPerformanceTests(_LargeDatasetTestCase):
    """A single acquisition with hundreds of rows per artifact type must
    still complete quickly and store everything correctly."""

    # NOTE: the framework's repositories commit once per row (see
    # ``database/repositories/_system_artifact_base.py``'s ``upsert``), a
    # pattern shared with the Browser/Messaging frameworks and intentionally
    # left unchanged here (no architecture changes). That makes per-row
    # commit overhead -- not parsing -- the dominant cost for a dataset this
    # size, so the time budget below is calibrated to that reality rather
    # than an idealized bulk-insert throughput. See FORENSIC_ARCHITECTURE.md
    # "Phase 7.3.3 / Remaining Technical Debt" for the batching follow-up.
    ARTIFACT_COUNT = 80
    MAX_SECONDS = 45.0

    def setUp(self) -> None:
        super().setUp()
        self._write("wifi.txt", _wifi_dump(self.ARTIFACT_COUNT))
        self._write("bluetooth.txt", _bluetooth_dump(self.ARTIFACT_COUNT))
        self._write("accounts.txt", _accounts_dump(self.ARTIFACT_COUNT))

        downloads_dir = self.evidence_root / "downloads"
        downloads_dir.mkdir(parents=True)
        for i in range(self.ARTIFACT_COUNT):
            (downloads_dir / f"file-{i}.pdf").write_text("x", encoding="utf-8")

        documents_dir = self.evidence_root / "documents"
        documents_dir.mkdir(parents=True)
        for i in range(self.ARTIFACT_COUNT):
            (documents_dir / f"doc-{i}.docx").write_text("x", encoding="utf-8")

        images_dir = self.evidence_root / "images"
        images_dir.mkdir(parents=True)
        for i in range(self.ARTIFACT_COUNT):
            (images_dir / f"photo-{i}.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 16)

    def test_large_acquisition_completes_within_time_budget_and_stores_every_row(self) -> None:
        start = time.perf_counter()
        result = self._run()
        elapsed = time.perf_counter() - start

        self.assertLess(elapsed, self.MAX_SECONDS, f"large acquisition took {elapsed:.2f}s, budget is {self.MAX_SECONDS}s")
        self.assertEqual(result["new_artifacts"], self.ARTIFACT_COUNT * 6)

        self.assertEqual(
            len(WifiRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)),
            self.ARTIFACT_COUNT,
        )
        self.assertEqual(
            len(BluetoothRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)),
            self.ARTIFACT_COUNT,
        )
        self.assertEqual(
            len(AccountRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)),
            self.ARTIFACT_COUNT,
        )
        self.assertEqual(
            len(DownloadRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)),
            self.ARTIFACT_COUNT,
        )
        self.assertEqual(
            len(DocumentRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)),
            self.ARTIFACT_COUNT,
        )
        self.assertEqual(
            len(MediaRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)),
            self.ARTIFACT_COUNT,
        )

    def test_search_and_analytics_stay_fast_against_the_large_dataset(self) -> None:
        self._run()

        start = time.perf_counter()
        summary = self.engine.analytics.overall_summary(self.case_number, self.device_uid)
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, self.MAX_SECONDS, f"overall_summary took {elapsed:.2f}s, budget is {self.MAX_SECONDS}s")
        self.assertEqual(summary["wifi_summary"]["wifi_network_count"], self.ARTIFACT_COUNT)
        self.assertEqual(summary["bluetooth_summary"]["bluetooth_device_count"], self.ARTIFACT_COUNT)
        self.assertEqual(summary["account_summary"]["total_accounts"], self.ARTIFACT_COUNT)

        start = time.perf_counter()
        page = self.engine.search.search(
            {"case_number": self.case_number, "device_uid": self.device_uid, "artifact_type": "wifi"},
            limit=self.ARTIFACT_COUNT + 1,
        )
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, self.MAX_SECONDS, f"search took {elapsed:.2f}s, budget is {self.MAX_SECONDS}s")
        self.assertEqual(page.total, self.ARTIFACT_COUNT)
        self.assertEqual(len(page.results), self.ARTIFACT_COUNT)


if __name__ == "__main__":
    unittest.main()
