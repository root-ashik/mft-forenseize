"""Phase 7.3.3: pure ``readers.py`` unit tests for Wi-Fi/Bluetooth/SIM/Accounts/
Downloads/Media technical-metadata helpers.

No database, no filesystem beyond a couple of tiny generated fixture files
(a WAV for the audio-duration test) -- mirrors the style of
``ReadersUnitTests`` in ``tests/test_android_system_parser.py``.
"""

from __future__ import annotations

import tempfile
import unittest
import wave
from pathlib import Path

from core.system.parsers import readers

_WIFI_DUMP = """\
Wi-Fi is enabled
Configured networks:
NetworkID: 0 SSID: "HomeWifi" BSSID: any KeyMgmt: [WPA2_PSK] PRIORITY: 12
NetworkID: 1 SSID: "HiddenNet" BSSID: any hiddenSSID=true KeyMgmt: [WPA2_PSK] PRIORITY: 3
Scan results:
SSID: "CoffeeShop" BSSID: aa:bb:cc:dd:ee:ff Freq: 2437 level: -65 KeyMgmt: [OPEN]
ClientModeManager:
  mWifiInfo SSID: "HomeWifi", BSSID: 11:22:33:44:55:66, MAC: 22:33:44:55:66:77
LinkProperties: {InterfaceName: wlan0 LinkAddresses: [ 192.168.1.5/24 ] DnsAddresses: [ /8.8.8.8,/8.8.4.4 ] Gateways: [ /192.168.1.1 ] IP assignment: DHCP}
"""

_BLUETOOTH_DUMP = """\
Bonded devices:
3C:5A:B4:11:22:33 [ACL: CONNECTED (0), TRUSTED: true] name: Car Stereo, bondState: BOND_BONDED, deviceClass: 0x240404
AC:37:43:44:55:66 [ACL: DISCONNECTED (0)] name: Old Speaker, bondState: BOND_BONDED, deviceClass: 0x240418
"""

_ACCOUNTS_DUMP = """\
Accounts: 4
  Account {name=user@gmail.com, type=com.google}
  Account {name=+15551234567, type=com.whatsapp}
  Account {name=someone, type=com.facebook.orca}
  Account {name=other, type=com.example.custom}
sync is enabled
"""

_DUAL_SIM_GETPROP = """\
[gsm.sim.state]: [READY,ABSENT]
[gsm.operator.alpha]: [Test Carrier,]
[gsm.sim.operator.numeric]: [310260,]
[gsm.sim.operator.iso-country]: [us,]
[gsm.sim.serial]: [8901260123456789012,]
[gsm.sim.phone-number]: [+15551234567,]
[gsm.network.roaming]: [false,]
"""

_SINGLE_SIM_GETPROP = """\
[gsm.sim.state]: [READY]
[gsm.operator.alpha]: [Solo Carrier]
[gsm.sim.operator.numeric]: [310150]
[gsm.sim.serial]: [1234567890123456789]
[gsm.network.roaming]: [true]
"""


class WifiReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.networks = {n["ssid"]: n for n in readers.parse_wifi_dumpsys(_WIFI_DUMP)}

    def test_configured_and_scan_result_networks_both_parsed(self) -> None:
        self.assertIn("HomeWifi", self.networks)
        self.assertIn("HiddenNet", self.networks)
        self.assertIn("CoffeeShop", self.networks)

    def test_configured_flag_set_only_for_configured_section(self) -> None:
        self.assertTrue(self.networks["HomeWifi"]["configured"])
        self.assertTrue(self.networks["HiddenNet"]["configured"])
        self.assertFalse(self.networks["CoffeeShop"]["configured"])

    def test_priority_parsed_from_configured_network_line(self) -> None:
        self.assertEqual(self.networks["HomeWifi"]["priority"], 12)
        self.assertEqual(self.networks["HiddenNet"]["priority"], 3)

    def test_hidden_flag_detected(self) -> None:
        self.assertTrue(self.networks["HiddenNet"]["hidden"])
        self.assertFalse(self.networks["HomeWifi"]["hidden"])

    def test_currently_connected_network_flagged_and_carries_ip_config(self) -> None:
        home = self.networks["HomeWifi"]
        self.assertTrue(home["is_connected"])
        self.assertEqual(home["ip_address"], "192.168.1.5")
        self.assertEqual(home["gateway"], "192.168.1.1")
        self.assertEqual(home["dns_servers"], ["8.8.8.8", "8.8.4.4"])
        self.assertEqual(home["mac_address"], "22:33:44:55:66:77")
        self.assertEqual(home["ip_assignment"], "DHCP")

    def test_non_connected_networks_do_not_carry_ip_config(self) -> None:
        hidden = self.networks["HiddenNet"]
        self.assertFalse(hidden["is_connected"])
        self.assertIsNone(hidden["ip_address"])
        self.assertIsNone(hidden["gateway"])

    def test_scan_result_frequency_and_level_parsed(self) -> None:
        coffee = self.networks["CoffeeShop"]
        self.assertEqual(coffee["frequency_mhz"], 2437)
        self.assertEqual(coffee["signal_level_dbm"], -65)

    def test_empty_input_returns_empty_list(self) -> None:
        self.assertEqual(readers.parse_wifi_dumpsys(""), [])


class BluetoothReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.devices = {d["device_address"]: d for d in readers.parse_bluetooth_dumpsys(_BLUETOOTH_DUMP)}

    def test_both_devices_parsed(self) -> None:
        self.assertEqual(len(self.devices), 2)

    def test_connected_device_flagged(self) -> None:
        connected = self.devices["3C:5A:B4:11:22:33"]
        self.assertTrue(connected["is_connected"])
        self.assertEqual(connected["bond_state"], "BONDED")
        self.assertEqual(connected["device_name"], "Car Stereo")
        self.assertEqual(connected["device_class"], "0x240404")

    def test_disconnected_bonded_device_not_flagged_connected(self) -> None:
        disconnected = self.devices["AC:37:43:44:55:66"]
        self.assertFalse(disconnected["is_connected"])
        self.assertEqual(disconnected["bond_state"], "BONDED")

    def test_manufacturer_resolved_from_known_oui_prefix(self) -> None:
        self.assertEqual(self.devices["3C:5A:B4:11:22:33"]["manufacturer"], "Google")
        self.assertEqual(self.devices["AC:37:43:44:55:66"]["manufacturer"], "Samsung")

    def test_unknown_oui_prefix_returns_none(self) -> None:
        self.assertIsNone(readers.bluetooth_manufacturer_from_mac("00:00:00:11:22:33"))

    def test_first_paired_and_connection_history_are_present_but_unfabricated(self) -> None:
        for device in self.devices.values():
            self.assertIsNone(device["first_paired"])
            self.assertEqual(device["connection_history"], [])


class SimReaderTests(unittest.TestCase):
    def test_dual_sim_produces_two_slots(self) -> None:
        properties = readers.parse_getprop(_DUAL_SIM_GETPROP)
        sims = readers.parse_sim_properties(properties)
        self.assertEqual(len(sims), 2)
        by_slot = {sim["slot"]: sim for sim in sims}
        self.assertEqual(by_slot[0]["sim_state"], "READY")
        self.assertEqual(by_slot[0]["carrier_name"], "Test Carrier")
        self.assertTrue(by_slot[0]["active_state"])
        self.assertEqual(by_slot[1]["sim_state"], "ABSENT")
        self.assertFalse(by_slot[1]["active_state"])
        self.assertIsNone(by_slot[1]["carrier_name"])

    def test_iccid_mirrors_sim_serial(self) -> None:
        properties = readers.parse_getprop(_DUAL_SIM_GETPROP)
        sims = readers.parse_sim_properties(properties)
        slot0 = next(s for s in sims if s["slot"] == 0)
        self.assertEqual(slot0["iccid"], slot0["sim_serial"])
        self.assertEqual(slot0["iccid"], "8901260123456789012")

    def test_roaming_state_parsed_as_boolean(self) -> None:
        properties = readers.parse_getprop(_DUAL_SIM_GETPROP)
        sims = readers.parse_sim_properties(properties)
        self.assertFalse(next(s for s in sims if s["slot"] == 0)["roaming_state"])

    def test_single_sim_device_yields_one_slot(self) -> None:
        properties = readers.parse_getprop(_SINGLE_SIM_GETPROP)
        sims = readers.parse_sim_properties(properties)
        self.assertEqual(len(sims), 1)
        self.assertEqual(sims[0]["slot"], 0)
        self.assertTrue(sims[0]["roaming_state"])

    def test_no_sim_state_property_returns_empty_list(self) -> None:
        self.assertEqual(readers.parse_sim_properties({}), [])


class AccountProviderClassificationTests(unittest.TestCase):
    def test_known_providers_classified(self) -> None:
        accounts = {a["account_name"]: a for a in readers.parse_accounts_dumpsys(_ACCOUNTS_DUMP)}
        self.assertEqual(accounts["user@gmail.com"]["provider"], "Google")
        self.assertEqual(accounts["+15551234567"]["provider"], "WhatsApp")
        self.assertEqual(accounts["someone"]["provider"], "Messenger")

    def test_unrecognized_account_type_has_no_provider(self) -> None:
        accounts = {a["account_name"]: a for a in readers.parse_accounts_dumpsys(_ACCOUNTS_DUMP)}
        self.assertIsNone(accounts["other"]["provider"])

    def test_classify_account_provider_directly(self) -> None:
        self.assertEqual(readers.classify_account_provider("com.samsung.android.account"), "Samsung")
        self.assertEqual(readers.classify_account_provider("com.microsoft.office.outlook"), "Microsoft")
        self.assertEqual(readers.classify_account_provider("org.telegram.messenger"), "Telegram")
        self.assertEqual(readers.classify_account_provider("org.thoughtcrime.securesms"), "Signal")
        self.assertEqual(readers.classify_account_provider("com.instagram.android"), "Instagram")
        self.assertIsNone(readers.classify_account_provider(None))
        self.assertIsNone(readers.classify_account_provider(""))


class DownloadHelperTests(unittest.TestCase):
    def test_completed_download_state(self) -> None:
        self.assertEqual(readers.download_completion_state("movie.mp4"), "completed")

    def test_interrupted_download_suffixes(self) -> None:
        for suffix in (".crdownload", ".part", ".partial", ".tmp", ".download"):
            self.assertEqual(readers.download_completion_state(f"movie.mp4{suffix}"), "interrupted")

    def test_mime_type_guessed_from_extension(self) -> None:
        self.assertEqual(readers.guess_mime_type("photo.jpg"), "image/jpeg")
        self.assertEqual(readers.guess_mime_type("document.pdf"), "application/pdf")
        self.assertIsNone(readers.guess_mime_type("no_extension_at_all"))


class GpsCoordinateConversionTests(unittest.TestCase):
    def test_northern_eastern_hemisphere_stays_positive(self) -> None:
        lat = readers._convert_gps_coordinate((37.0, 25.0, 10.0), "N")
        self.assertAlmostEqual(lat, 37.0 + 25.0 / 60 + 10.0 / 3600)

    def test_southern_western_hemisphere_becomes_negative(self) -> None:
        lon = readers._convert_gps_coordinate((122.0, 25.0, 0.0), "W")
        self.assertLess(lon, 0)

    def test_missing_value_or_ref_returns_none(self) -> None:
        self.assertIsNone(readers._convert_gps_coordinate(None, "N"))
        self.assertIsNone(readers._convert_gps_coordinate((1, 2, 3), None))

    def test_image_without_gps_exif_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            from PIL import Image

            path = Path(tmp_dir) / "plain.png"
            Image.new("RGB", (4, 4)).save(path)
            self.assertIsNone(readers.image_gps_coordinates(path))


class AudioVideoTechnicalMetadataTests(unittest.TestCase):
    def _write_silent_wav(self, path: Path, seconds: float = 0.5) -> None:
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(8000)
            handle.writeframes(b"\x00\x00" * int(8000 * seconds))

    def test_audio_duration_extracted_from_wav(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "sample.wav"
            self._write_silent_wav(path, seconds=0.5)
            metadata = readers.audio_video_technical_metadata(path)
            self.assertIn("duration_seconds", metadata)
            self.assertAlmostEqual(metadata["duration_seconds"], 0.5, delta=0.05)

    def test_unsupported_or_missing_file_returns_empty_dict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "not_really_media.bin"
            path.write_bytes(b"not a real media file")
            self.assertEqual(readers.audio_video_technical_metadata(path), {})

    def test_media_technical_metadata_dispatches_by_type(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            from PIL import Image

            image_path = Path(tmp_dir) / "photo.png"
            Image.new("RGB", (10, 20)).save(image_path)
            metadata = readers.media_technical_metadata(image_path, "image")
            self.assertEqual(metadata["width"], 10)
            self.assertEqual(metadata["height"], 20)

            wav_path = Path(tmp_dir) / "clip.wav"
            self._write_silent_wav(wav_path, seconds=0.25)
            audio_metadata = readers.media_technical_metadata(wav_path, "audio")
            self.assertIn("duration_seconds", audio_metadata)

            self.assertEqual(readers.media_technical_metadata(image_path, "document"), {})


if __name__ == "__main__":
    unittest.main()
