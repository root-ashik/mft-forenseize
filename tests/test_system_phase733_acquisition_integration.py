"""Phase 7.3.3: full ADB -> SystemArtifactsCollector -> Evidence Database ->
AndroidSystemParser -> SystemEngine -> Repositories -> Timeline pipeline,
exercised through :class:`~core.extraction_manager.ExtractionManager` exactly
the way a real acquisition invokes it (mirrors
``tests/test_system_acquisition_integration.py``'s Phase 7.3.2 style, but
covering the Wi-Fi/Bluetooth/Accounts/SIM artifacts this phase adds).
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.extraction_manager import ExtractionManager
from database.repositories.account_repository import AccountRepository
from database.repositories.bluetooth_repository import BluetoothRepository
from database.repositories.sim_repository import SimRepository
from database.repositories.timeline_repository import TimelineRepository
from database.repositories.wifi_repository import WifiRepository

_WIFI_DUMP = (
    "Configured networks:\n"
    'NetworkID: 0 SSID: "OfficeWifi" BSSID: any KeyMgmt: [WPA2_PSK] PRIORITY: 7\n'
    "ClientModeManager:\n"
    '  mWifiInfo SSID: "OfficeWifi", BSSID: 11:22:33:44:55:66, MAC: 22:33:44:55:66:77\n'
    "LinkProperties: {LinkAddresses: [ 10.0.0.5/24 ] Gateways: [ /10.0.0.1 ] IP assignment: DHCP}\n"
)
_BLUETOOTH_DUMP = (
    "Bonded devices:\n"
    "3C:5A:B4:99:88:77 [ACL: CONNECTED (0)] name: Office Headset, bondState: BOND_BONDED, deviceClass: 0x240404\n"
)
_ACCOUNTS_DUMP = "Accounts: 1\n  Account {name=worker@gmail.com, type=com.google}\n"
_GETPROP_DUMP = (
    "[ro.product.model]: [Pixel Test]\n"
    "[ro.product.manufacturer]: [Google]\n"
    "[gsm.sim.state]: [READY]\n"
    "[gsm.operator.alpha]: [Acquisition Carrier]\n"
    "[gsm.sim.operator.numeric]: [310260]\n"
)


class _Phase733ADBManager:
    """Fake device returning canned Wi-Fi/Bluetooth/Accounts/SIM dumps."""

    def __init__(self) -> None:
        self.calls = []

    def run_adb(self, command, timeout=None):
        args = command if isinstance(command, list) else command.split()
        self.calls.append(list(args))
        text = " ".join(str(a) for a in args)

        if "echo $EXTERNAL_STORAGE" in text:
            return "/storage/emulated/0"
        if args == ["shell", "dumpsys", "wifi"]:
            return _WIFI_DUMP
        if args == ["shell", "dumpsys", "bluetooth_manager"]:
            return _BLUETOOTH_DUMP
        if args == ["shell", "dumpsys", "account"]:
            return _ACCOUNTS_DUMP
        if args == ["shell", "getprop"]:
            return _GETPROP_DUMP
        if args[:2] == ["shell", "dumpsys"]:
            return ""
        if args == ["shell", "df"]:
            return ""
        return ""


def _make_manager(tmp_dir: str, adb, case_number: str, db_path: str) -> ExtractionManager:
    return ExtractionManager(
        adb_manager=adb,
        case_path=str(Path(tmp_dir) / case_number),
        device_id="device_1",
        case_number=case_number,
        db_path=db_path,
    )


class Phase733AcquisitionIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp_dir.cleanup)
        self.tmp_dir = self._tmp_dir.name
        self.db_path = str(Path(self.tmp_dir) / "evidence.db")

    def test_full_pipeline_populates_wifi_bluetooth_account_sim_tables(self) -> None:
        adb = _Phase733ADBManager()
        manager = _make_manager(self.tmp_dir, adb, "CASE-733-ACQ-1", self.db_path)
        manager.run_acquisition(profile="custom", custom_stages=["system_artifacts"])

        wifi_rows = WifiRepository(self.db_path).filter(case_number="CASE-733-ACQ-1", device_uid="device_1")
        self.assertEqual({row["ssid"] for row in wifi_rows}, {"OfficeWifi"})

        bluetooth_rows = BluetoothRepository(self.db_path).filter(case_number="CASE-733-ACQ-1", device_uid="device_1")
        self.assertEqual({row["device_name"] for row in bluetooth_rows}, {"Office Headset"})

        account_rows = AccountRepository(self.db_path).filter(case_number="CASE-733-ACQ-1", device_uid="device_1")
        self.assertEqual({row["account_name"] for row in account_rows}, {"worker@gmail.com"})

        sim_rows = SimRepository(self.db_path).filter(case_number="CASE-733-ACQ-1", device_uid="device_1")
        self.assertEqual({row["carrier_name"] for row in sim_rows}, {"Acquisition Carrier"})

    def test_full_pipeline_publishes_phase_733_timeline_events(self) -> None:
        adb = _Phase733ADBManager()
        manager = _make_manager(self.tmp_dir, adb, "CASE-733-ACQ-2", self.db_path)
        manager.run_acquisition(profile="custom", custom_stages=["system_artifacts"])

        events = TimelineRepository(self.db_path).filter(case_number="CASE-733-ACQ-2", device_uid="device_1", source="system")
        event_types = {event["event_type"] for event in events}
        self.assertIn("wifi_saved", event_types)
        self.assertIn("wifi_connected", event_types)
        self.assertIn("bluetooth_paired", event_types)
        self.assertIn("bluetooth_connected", event_types)
        self.assertIn("account_added", event_types)
        self.assertIn("sim_inserted", event_types)

    def test_rerunning_acquisition_does_not_duplicate_wifi_bluetooth_account_sim_rows(self) -> None:
        adb = _Phase733ADBManager()
        manager = _make_manager(self.tmp_dir, adb, "CASE-733-ACQ-3", self.db_path)

        manager.run_acquisition(profile="custom", custom_stages=["system_artifacts"])
        manager.run_acquisition(profile="custom", custom_stages=["system_artifacts"])
        manager.run_acquisition(profile="custom", custom_stages=["system_artifacts"])

        self.assertEqual(len(WifiRepository(self.db_path).filter(case_number="CASE-733-ACQ-3", device_uid="device_1")), 1)
        self.assertEqual(len(BluetoothRepository(self.db_path).filter(case_number="CASE-733-ACQ-3", device_uid="device_1")), 1)
        self.assertEqual(len(AccountRepository(self.db_path).filter(case_number="CASE-733-ACQ-3", device_uid="device_1")), 1)
        self.assertEqual(len(SimRepository(self.db_path).filter(case_number="CASE-733-ACQ-3", device_uid="device_1")), 1)

        events = TimelineRepository(self.db_path).filter(case_number="CASE-733-ACQ-3", device_uid="device_1", source="system")
        dedup_keys = [event["dedup_key"] for event in events]
        self.assertEqual(len(dedup_keys), len(set(dedup_keys)))

    def test_a_failing_dumpsys_command_does_not_abort_the_rest_of_the_acquisition(self) -> None:
        class _FlakyADBManager(_Phase733ADBManager):
            def run_adb(self, command, timeout=None):
                args = command if isinstance(command, list) else command.split()
                if args == ["shell", "dumpsys", "bluetooth_manager"]:
                    raise RuntimeError("device blocked bluetooth_manager dumpsys")
                return super().run_adb(command, timeout=timeout)

        adb = _FlakyADBManager()
        manager = _make_manager(self.tmp_dir, adb, "CASE-733-ACQ-4", self.db_path)
        result = manager.run_acquisition(profile="custom", custom_stages=["system_artifacts"])

        self.assertEqual(result["status"], "success")
        wifi_rows = WifiRepository(self.db_path).filter(case_number="CASE-733-ACQ-4", device_uid="device_1")
        self.assertTrue(wifi_rows, "Wi-Fi should still be acquired/parsed even though bluetooth_manager failed")
        bluetooth_rows = BluetoothRepository(self.db_path).filter(case_number="CASE-733-ACQ-4", device_uid="device_1")
        self.assertEqual(bluetooth_rows, [])


if __name__ == "__main__":
    unittest.main()
