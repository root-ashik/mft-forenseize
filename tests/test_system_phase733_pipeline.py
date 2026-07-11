"""Phase 7.3.3: end-to-end parser -> builder -> engine timeline event tests.

Covers the new Wi-Fi/Bluetooth/Accounts/SIM/Downloads/Recent Documents
event semantics (``wifi_saved``/``wifi_connected``/``wifi_disconnected``,
``bluetooth_paired``/``bluetooth_connected``/``bluetooth_disconnected``,
``account_added``/``account_updated``/``account_removed``,
``sim_inserted``/``sim_removed``, ``download_detected``/
``download_completed``/``download_interrupted``, ``document_opened``/
``document_recent``) plus duplicate prevention across re-acquisitions.
"""

from __future__ import annotations

import tempfile
import unittest
import wave
from pathlib import Path

from core.system.artifact_builder import SystemArtifactBuilder
from core.system.bootstrap import create_system_engine
from core.system.models import DownloadArtifact, SystemSource
from core.system.parser_base import ParserContext
from database.repositories.account_repository import AccountRepository
from database.repositories.bluetooth_repository import BluetoothRepository
from database.repositories.download_repository import DownloadRepository
from database.repositories.media_repository import DocumentRepository, MediaRepository
from database.repositories.sim_repository import SimRepository
from database.repositories.timeline_repository import TimelineRepository
from database.repositories.wifi_repository import WifiRepository

_WIFI_CONNECTED_DUMP = """\
Configured networks:
NetworkID: 0 SSID: "HomeWifi" BSSID: any KeyMgmt: [WPA2_PSK] PRIORITY: 10
ClientModeManager:
  mWifiInfo SSID: "HomeWifi", BSSID: 11:22:33:44:55:66, MAC: 22:33:44:55:66:77
LinkProperties: {LinkAddresses: [ 192.168.1.5/24 ] Gateways: [ /192.168.1.1 ] IP assignment: DHCP}
"""

_WIFI_DISCONNECTED_DUMP = """\
Configured networks:
NetworkID: 0 SSID: "HomeWifi" BSSID: any KeyMgmt: [WPA2_PSK] PRIORITY: 10
"""

_BLUETOOTH_CONNECTED_DUMP = """\
Bonded devices:
3C:5A:B4:11:22:33 [ACL: CONNECTED (0)] name: Car Stereo, bondState: BOND_BONDED, deviceClass: 0x240404
"""

_BLUETOOTH_DISCONNECTED_DUMP = """\
Bonded devices:
3C:5A:B4:11:22:33 [ACL: DISCONNECTED (0)] name: Car Stereo, bondState: BOND_BONDED, deviceClass: 0x240404
"""

_TWO_ACCOUNTS_DUMP = """\
Accounts: 2
  Account {name=alice@gmail.com, type=com.google}
  Account {name=+15551234567, type=com.whatsapp}
"""

_TWO_ACCOUNTS_SYNCED_DUMP = """\
Accounts: 2
  Account {name=alice@gmail.com, type=com.google}
  Account {name=+15551234567, type=com.whatsapp}
sync is enabled
"""

_ONE_ACCOUNT_SYNCED_DUMP = """\
Accounts: 1
  Account {name=alice@gmail.com, type=com.google}
sync is enabled
"""

_DUAL_SIM_DUMP = "[gsm.sim.state]: [READY,READY]\n[gsm.operator.alpha]: [Carrier A,Carrier B]\n"
_SINGLE_SIM_DUMP = "[gsm.sim.state]: [READY]\n[gsm.operator.alpha]: [Carrier A]\n"


class _EnginePipelineTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "phase733.db")
        self.case_number = "CASE-733"
        self.device_uid = "DEV-733"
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

    def _event_types(self, run_result: dict) -> set:
        types = set()
        for stored in run_result["stored"]:
            types.update(event.event_type for event in stored.timeline_events)
        return types


class WifiConnectionTransitionTests(_EnginePipelineTestCase):
    def test_first_acquisition_emits_saved_and_connected(self) -> None:
        self._write("wifi.txt", _WIFI_CONNECTED_DUMP)
        result = self._run()
        self.assertEqual(self._event_types(result), {"wifi_saved", "wifi_connected"})

        rows = WifiRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)
        self.assertEqual(len(rows), 1)

    def test_disconnecting_emits_only_disconnected_and_does_not_duplicate_row(self) -> None:
        self._write("wifi.txt", _WIFI_CONNECTED_DUMP)
        self._run()

        self._write("wifi.txt", _WIFI_DISCONNECTED_DUMP)
        second_result = self._run()
        self.assertEqual(self._event_types(second_result), {"wifi_disconnected"})

        rows = WifiRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)
        self.assertEqual(len(rows), 1)

    def test_reconnecting_after_disconnect_emits_connected_again(self) -> None:
        self._write("wifi.txt", _WIFI_CONNECTED_DUMP)
        self._run()
        self._write("wifi.txt", _WIFI_DISCONNECTED_DUMP)
        self._run()
        self._write("wifi.txt", _WIFI_CONNECTED_DUMP)
        third_result = self._run()
        self.assertEqual(self._event_types(third_result), {"wifi_connected"})

    def test_no_state_change_emits_no_events(self) -> None:
        self._write("wifi.txt", _WIFI_CONNECTED_DUMP)
        self._run()
        self._write("wifi.txt", _WIFI_CONNECTED_DUMP)
        second_result = self._run()
        self.assertEqual(self._event_types(second_result), set())


class BluetoothConnectionTransitionTests(_EnginePipelineTestCase):
    def test_first_acquisition_emits_paired_and_connected(self) -> None:
        self._write("bluetooth.txt", _BLUETOOTH_CONNECTED_DUMP)
        result = self._run()
        self.assertEqual(self._event_types(result), {"bluetooth_paired", "bluetooth_connected"})

    def test_disconnecting_emits_only_disconnected_and_does_not_duplicate_row(self) -> None:
        self._write("bluetooth.txt", _BLUETOOTH_CONNECTED_DUMP)
        self._run()
        self._write("bluetooth.txt", _BLUETOOTH_DISCONNECTED_DUMP)
        second_result = self._run()
        self.assertEqual(self._event_types(second_result), {"bluetooth_disconnected"})

        rows = BluetoothRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)
        self.assertEqual(len(rows), 1)


class AccountLifecycleTests(_EnginePipelineTestCase):
    def test_two_new_accounts_emit_account_added_twice(self) -> None:
        self._write("accounts.txt", _TWO_ACCOUNTS_DUMP)
        result = self._run()
        types = [event.event_type for stored in result["stored"] for event in stored.timeline_events]
        self.assertEqual(types.count("account_added"), 2)

    def test_sync_toggle_on_existing_account_emits_account_updated(self) -> None:
        self._write("accounts.txt", _TWO_ACCOUNTS_DUMP)
        self._run()
        self._write("accounts.txt", _TWO_ACCOUNTS_SYNCED_DUMP)
        second_result = self._run()
        self.assertEqual(self._event_types(second_result), {"account_updated"})

    def test_account_missing_from_a_later_non_empty_run_is_removed(self) -> None:
        self._write("accounts.txt", _TWO_ACCOUNTS_DUMP)
        self._run()
        self._write("accounts.txt", _ONE_ACCOUNT_SYNCED_DUMP)
        second_result = self._run()
        self.assertIn("account_removed", self._event_types(second_result))

        rows = AccountRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)
        self.assertEqual(len(rows), 2)  # row itself is not deleted, only flagged via the timeline


class SimLifecycleTests(_EnginePipelineTestCase):
    def test_dual_sim_first_acquisition_emits_two_inserted_events(self) -> None:
        self._write("properties.txt", _DUAL_SIM_DUMP)
        result = self._run()
        types = [event.event_type for stored in result["stored"] for event in stored.timeline_events]
        self.assertEqual(types.count("sim_inserted"), 2)

    def test_slot_missing_from_later_run_is_removed(self) -> None:
        self._write("properties.txt", _DUAL_SIM_DUMP)
        self._run()
        self._write("properties.txt", _SINGLE_SIM_DUMP)
        second_result = self._run()
        self.assertIn("sim_removed", self._event_types(second_result))

        rows = SimRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)
        self.assertEqual({row["external_sim_id"] for row in rows}, {"sim-slot-0", "sim-slot-1"})


class DocumentRecentRenameTests(_EnginePipelineTestCase):
    def test_document_opened_then_document_recent_on_touch(self) -> None:
        documents_dir = self.evidence_root / "documents"
        documents_dir.mkdir(parents=True)
        doc_path = documents_dir / "report.pdf"
        doc_path.write_text("hello", encoding="utf-8")

        first = self._run()
        self.assertIn("document_opened", self._event_types(first))

        doc_path.write_text("hello world, now longer", encoding="utf-8")
        second = self._run()
        self.assertEqual(self._event_types(second), {"document_recent"})


class MediaMetadataEndToEndTests(_EnginePipelineTestCase):
    def test_image_gets_resolution_and_audio_gets_duration_via_full_pipeline(self) -> None:
        from PIL import Image

        images_dir = self.evidence_root / "images"
        images_dir.mkdir(parents=True)
        Image.new("RGB", (32, 24)).save(images_dir / "photo.png")

        audio_dir = self.evidence_root / "audio"
        audio_dir.mkdir(parents=True)
        with wave.open(str(audio_dir / "clip.wav"), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(8000)
            handle.writeframes(b"\x00\x00" * 4000)

        self._run()

        media_rows = MediaRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)
        by_name = {row["file_name"]: row for row in media_rows}
        self.assertEqual(len(by_name), 2)

        import json

        photo_metadata = json.loads(by_name["photo.png"]["metadata_json"])
        self.assertEqual(photo_metadata["width"], 32)
        self.assertEqual(photo_metadata["height"], 24)

        clip_metadata = json.loads(by_name["clip.wav"]["metadata_json"])
        self.assertIn("duration_seconds", clip_metadata)


class DownloadTransitionUnitTests(unittest.TestCase):
    """Direct :class:`SystemArtifactBuilder` unit tests for the completion-state transition.

    A completion-state flip for the *same* ``external_download_id`` cannot
    be exercised realistically through the filesystem-driven parser (the
    id is the file path, and a download manager finishing a transfer
    renames the file to a new path/new id) -- calling
    :meth:`SystemArtifactBuilder._store_download` directly with two
    successive :class:`DownloadArtifact` versions isolates exactly the
    transition logic being tested.
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "download_unit.db")
        self.builder = SystemArtifactBuilder(self.db_path)
        source = SystemSource(
            case_number="CASE-DL",
            device_uid="DEV-DL",
            source_key="android_system",
            external_source_id="android-system-DEV-DL",
        )
        stored_source = self.builder.upsert_source(source)
        self.scope = dict(
            case_number="CASE-DL", device_uid="DEV-DL", source_key="android_system", source_id=stored_source["source_id"]
        )

    def _entry(self, state: str) -> DownloadArtifact:
        return DownloadArtifact(
            external_download_id="/sdcard/Download/movie.mp4",
            file_name="movie.mp4",
            file_path="/sdcard/Download/movie.mp4",
            file_size=1024,
            modified_time="2024-01-01 00:00:00",
            metadata={"completion_state": state, "mime_type": "video/mp4"},
        )

    def test_creation_emits_detected_and_completed(self) -> None:
        from core.system.artifact_builder import StoredSourceResult

        stored = StoredSourceResult(source={"source_id": self.scope["source_id"]})
        events = self.builder._store_download(self._entry("completed"), self.scope, stored, "android_system")
        self.assertEqual({e.event_type for e in events}, {"download_detected", "download_completed"})

    def test_creation_of_interrupted_download_emits_interrupted(self) -> None:
        from core.system.artifact_builder import StoredSourceResult

        stored = StoredSourceResult(source={"source_id": self.scope["source_id"]})
        events = self.builder._store_download(self._entry("interrupted"), self.scope, stored, "android_system")
        self.assertEqual({e.event_type for e in events}, {"download_detected", "download_interrupted"})

    def test_transition_from_interrupted_to_completed_emits_completed_only(self) -> None:
        from core.system.artifact_builder import StoredSourceResult

        stored = StoredSourceResult(source={"source_id": self.scope["source_id"]})
        self.builder._store_download(self._entry("interrupted"), self.scope, stored, "android_system")

        second_stored = StoredSourceResult(source={"source_id": self.scope["source_id"]})
        events = self.builder._store_download(self._entry("completed"), self.scope, second_stored, "android_system")
        self.assertEqual({e.event_type for e in events}, {"download_completed"})

        rows = DownloadRepository(self.db_path).filter(case_number="CASE-DL", device_uid="DEV-DL")
        self.assertEqual(len(rows), 1)


class DuplicatePreventionAcrossRepeatedAcquisitionsTests(_EnginePipelineTestCase):
    def test_rerunning_the_same_dumps_creates_no_duplicate_rows_or_events(self) -> None:
        self._write("wifi.txt", _WIFI_CONNECTED_DUMP)
        self._write("bluetooth.txt", _BLUETOOTH_CONNECTED_DUMP)
        self._write("accounts.txt", _TWO_ACCOUNTS_DUMP)
        self._write("properties.txt", _DUAL_SIM_DUMP)

        self._run()
        self._run()
        self._run()

        self.assertEqual(len(WifiRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)), 1)
        self.assertEqual(
            len(BluetoothRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)), 1
        )
        self.assertEqual(len(AccountRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)), 2)
        self.assertEqual(len(SimRepository(self.db_path).filter(case_number=self.case_number, device_uid=self.device_uid)), 2)

        timeline_repository = TimelineRepository(self.db_path)
        events = timeline_repository.filter(case_number=self.case_number, device_uid=self.device_uid, source="system")
        dedup_keys = [event["dedup_key"] for event in events]
        self.assertEqual(len(dedup_keys), len(set(dedup_keys)), "no dedup_key should repeat across timeline_events")


if __name__ == "__main__":
    unittest.main()
