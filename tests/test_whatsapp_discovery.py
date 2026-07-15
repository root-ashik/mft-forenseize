"""Phase 5.1 — WhatsApp artifact discovery tests."""

from __future__ import annotations

import re
import unittest
from typing import List, Set

from core.acquisition.shell_utils import FAILURE_MISSING, FAILURE_SANDBOX_RESTRICTED
from core.acquisition.whatsapp.discovery import WhatsAppDiscovery
from tests.adb_test_helpers import parse_shell_exists_path, respond_shell_exists


class _WhatsAppDiscoveryADB:
    def __init__(
        self,
        *,
        installed_packages: Set[str] | None = None,
        existing_paths: Set[str] | None = None,
        version_name: str = "2.24.1",
        android_version: str = "14",
        manufacturer: str = "Google",
        model: str = "Pixel 8",
    ) -> None:
        self.installed_packages = installed_packages or {"com.whatsapp", "com.whatsapp.w4b"}
        self.existing_paths = existing_paths or set()
        self.version_name = version_name
        self.android_version = android_version
        self.manufacturer = manufacturer
        self.model = model
        self.calls: List[list] = []

    def run_adb(self, command, timeout=None):
        self.calls.append(list(command) if isinstance(command, list) else command.split())
        args = self.calls[-1]

        if args[:4] == ["shell", "pm", "list", "packages"]:
            return "\n".join(f"package:{pkg}" for pkg in sorted(self.installed_packages))

        if args[:3] == ["shell", "getprop", "ro.build.version.release"]:
            return self.android_version
        if args[:3] == ["shell", "getprop", "ro.product.manufacturer"]:
            return self.manufacturer
        if args[:3] == ["shell", "getprop", "ro.product.model"]:
            return self.model

        if args[:3] == ["shell", "dumpsys", "package"]:
            package = args[3]
            if package in self.installed_packages:
                return f"versionName={self.version_name}"
            return ""

        exists_path = parse_shell_exists_path(args)
        if exists_path is not None:
            return respond_shell_exists(exists_path, self.existing_paths)

        if args[0] == "shell" and len(args) == 2 and args[1].startswith("stat -c"):
            match = re.search(r"'((?:\\'|[^'])*)'", args[1])
            path = match.group(1).replace("\\'", "'") if match else ""
            if path in self.existing_paths:
                return "4096 1710000000"
            return ""

        if args[0] == "shell" and len(args) == 2 and args[1].startswith("ls -ld"):
            return "-rw-rw---- 1 u0_a123 u0_a123 4096 2024-03-10 10:00 /path"

        return ""


class WhatsAppDiscoveryTests(unittest.TestCase):
    def test_discover_returns_required_artifact_fields(self) -> None:
        adb = _WhatsAppDiscoveryADB(
            existing_paths={
                "/storage/emulated/0/Android/media/com.whatsapp/WhatsApp/Databases/msgstore.db",
            }
        )
        logs: List[str] = []
        engine = WhatsAppDiscovery(
            adb.run_adb,
            "/storage/emulated/0",
            log=lambda level, message: logs.append(message) or message,
            timeout=5,
        )
        report = engine.discover()

        self.assertEqual(report["device_manufacturer"], "Google")
        self.assertEqual(report["device_model"], "Pixel 8")
        self.assertEqual(report["android_version"], "14")
        self.assertIn("whatsapp", report["packages"])
        self.assertIn("whatsapp_business", report["packages"])
        self.assertTrue(report["packages"]["whatsapp"]["installed"])
        self.assertEqual(report["packages"]["whatsapp"]["app_version"], "2.24.1")

        required_keys = {
            "artifact_name",
            "artifact_type",
            "path",
            "exists",
            "size",
            "modified_time",
            "accessible",
            "notes",
        }
        self.assertGreater(len(report["artifacts"]), 0)
        for artifact in report["artifacts"]:
            self.assertTrue(required_keys.issubset(artifact.keys()))

        msgstore = next(
            item for item in report["artifacts"]
            if item["path"].endswith("msgstore.db") and item["exists"]
        )
        self.assertEqual(msgstore["artifact_type"], "sqlite_database")
        self.assertTrue(msgstore["accessible"])
        self.assertGreater(msgstore["size"], 0)
        self.assertTrue(any("WhatsApp discovery complete" in entry for entry in logs))

    def test_sandbox_paths_reported_inaccessible(self) -> None:
        adb = _WhatsAppDiscoveryADB()
        engine = WhatsAppDiscovery(adb.run_adb, "/storage/emulated/0", timeout=5)
        report = engine.discover()

        sandbox_entries = [
            item for item in report["artifacts"]
            if item["path"].startswith("/data/data/com.whatsapp")
        ]
        self.assertGreater(len(sandbox_entries), 0)
        for entry in sandbox_entries:
            self.assertFalse(entry["accessible"])
            self.assertEqual(entry["notes"], FAILURE_SANDBOX_RESTRICTED)

    def test_missing_paths_reported_gracefully(self) -> None:
        adb = _WhatsAppDiscoveryADB(existing_paths=set())
        engine = WhatsAppDiscovery(adb.run_adb, "/storage/emulated/0", timeout=5)
        report = engine.discover()

        missing = [item for item in report["artifacts"] if not item["exists"] and item["notes"] == FAILURE_MISSING]
        self.assertGreater(len(missing), 0)

    def test_wal_and_shm_artifacts_detected(self) -> None:
        base = "/storage/emulated/0/Android/media/com.whatsapp/WhatsApp/Databases"
        adb = _WhatsAppDiscoveryADB(
            existing_paths={
                f"{base}/msgstore.db-wal",
                f"{base}/msgstore.db-shm",
            }
        )
        report = WhatsAppDiscovery(adb.run_adb, "/storage/emulated/0", timeout=5).discover()

        wal = next(item for item in report["artifacts"] if item["artifact_type"] == "wal_file" and item["exists"])
        shm = next(item for item in report["artifacts"] if item["artifact_type"] == "shm_file" and item["exists"])
        self.assertTrue(wal["accessible"])
        self.assertTrue(shm["accessible"])

    def test_business_package_included(self) -> None:
        adb = _WhatsAppDiscoveryADB(
            installed_packages={"com.whatsapp.w4b"},
            existing_paths={
                "/storage/emulated/0/Android/media/com.whatsapp.w4b/WhatsApp Business/Databases/wa.db",
            },
        )
        report = WhatsAppDiscovery(adb.run_adb, "/storage/emulated/0", timeout=5).discover()

        self.assertFalse(report["packages"]["whatsapp"]["installed"])
        self.assertTrue(report["packages"]["whatsapp_business"]["installed"])
        contact_db = next(
            item for item in report["artifacts"]
            if item["artifact_type"] == "contact_database" and item["exists"]
        )
        self.assertIn("com.whatsapp.w4b", contact_db["path"])

    def test_export_directories_are_discovered(self) -> None:
        adb = _WhatsAppDiscoveryADB(
            existing_paths={"/storage/emulated/0/Download/WhatsApp"}
        )
        report = WhatsAppDiscovery(adb.run_adb, "/storage/emulated/0", timeout=5).discover()
        exports = [
            item for item in report["artifacts"]
            if item["artifact_type"] == "exported_chat"
        ]
        self.assertGreater(len(exports), 0)
        self.assertTrue(any(item["path"].endswith("Download/WhatsApp") for item in exports))

    def test_modern_databases_directory_candidate_is_probed(self) -> None:
        path = "/storage/emulated/0/Android/media/com.whatsapp/WhatsApp/Databases"
        adb = _WhatsAppDiscoveryADB(existing_paths={path})
        report = WhatsAppDiscovery(adb.run_adb, "/storage/emulated/0", timeout=5).discover()
        matches = [
            item for item in report["artifacts"]
            if item["artifact_type"] == "backup_directory" and item["path"] == path
        ]
        self.assertEqual(len(matches), 1)
        self.assertTrue(matches[0]["accessible"])

    def test_rooted_device_probes_sandbox_msgstore(self) -> None:
        adb = _WhatsAppDiscoveryADB(
            existing_paths={"/data/data/com.whatsapp/databases/msgstore.db"}
        )
        report = WhatsAppDiscovery(
            adb.run_adb,
            "/storage/emulated/0",
            timeout=5,
            allow_sandbox_access=True,
        ).discover()
        sandbox_db = next(
            item for item in report["artifacts"]
            if item["path"] == "/data/data/com.whatsapp/databases/msgstore.db"
        )
        self.assertTrue(sandbox_db["exists"])
        self.assertTrue(sandbox_db["accessible"])

    def test_discovery_logs_every_probe(self) -> None:
        adb = _WhatsAppDiscoveryADB(
            existing_paths={"/storage/emulated/0/WhatsApp/Media/WhatsApp Images"}
        )
        diagnostics: List[str] = []
        report = WhatsAppDiscovery(
            adb.run_adb,
            "/storage/emulated/0",
            diagnostic=lambda level, message, **kwargs: diagnostics.append(message) or message,
            timeout=5,
        ).discover()

        self.assertTrue(any("Probing" in entry for entry in report["discovery_log"]))
        self.assertTrue(any("WHATSAPP DISCOVERY START" in entry for entry in diagnostics))
        self.assertTrue(any("WHATSAPP DISCOVERY END" in entry for entry in diagnostics))


if __name__ == "__main__":
    unittest.main()
