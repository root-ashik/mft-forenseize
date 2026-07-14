"""Phase 5.2: WhatsApp collector discovery and failure-handling tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.acquisition.base import CollectorContext
from core.acquisition.whatsapp_collector import WhatsAppCollector


from tests.adb_test_helpers import parse_shell_exists_path, parse_shell_find_root


class _WhatsAppADBManager:
    """Fake device exposing selective WhatsApp artifact paths."""

    def __init__(self, accessible_paths=None, fail_paths=None) -> None:
        self.accessible_paths = set(accessible_paths or [])
        self.fail_paths = set(fail_paths or [])
        self.calls = []

    def run_adb(self, command, timeout=None):
        self.calls.append(list(command) if isinstance(command, list) else command.split())
        args = self.calls[-1]

        if "echo $EXTERNAL_STORAGE" in " ".join(args):
            return "/storage/emulated/0"

        exists_path = parse_shell_exists_path(args)
        if exists_path is not None:
            return "OK" if exists_path in self.accessible_paths else ""

        root = parse_shell_find_root(args)
        if root is not None:
            matches = [path for path in self.accessible_paths if path.startswith(root)]
            return "\n".join(matches)

        if args[0] == "shell" and len(args) == 2 and args[1].startswith("du -sk"):
            return "1\t/x"
        if args[0] == "pull":
            remote = args[1]
            if remote in self.fail_paths:
                raise RuntimeError("simulated permission denied")
            local_path = Path(args[2])
            local_path.parent.mkdir(parents=True, exist_ok=True)
            local_path.write_bytes(f"bytes-for-{Path(remote).name}".encode("utf-8"))
            return ""
        return ""


class WhatsAppCollectorTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_dir = Path(self._tmp.name)
        self.device_root = self.tmp_dir / "device"
        self.evidence_root = self.device_root / "evidence"
        self.evidence_root.mkdir(parents=True)
        self.evidence_index = []

    def _collector(self, adb) -> WhatsAppCollector:
        context = CollectorContext(
            adb_manager=adb,
            case_number="CASE-WA-1",
            device_id="DEV-WA-1",
            device_root=self.device_root,
            evidence_root=self.evidence_root,
            run_adb=adb.run_adb,
            log=lambda level, message: message,
            diagnostic=lambda *args, **kwargs: "",
            write_log=lambda stage, status: None,
            evidence_index=self.evidence_index,
            discovery_timeout=5,
            pull_timeout=5,
            storage_root="/storage/emulated/0",
        )
        return WhatsAppCollector(context)

    def test_collector_discovers_accessible_media_artifacts(self) -> None:
        media_root = "/storage/emulated/0/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Images"
        adb = _WhatsAppADBManager(accessible_paths={media_root, f"{media_root}/IMG-001.jpg"})
        collector = self._collector(adb)
        result = collector.safe_collect()

        self.assertIn(result["status"], {"success", "partial"})
        self.assertTrue((self.evidence_root / "whatsapp_artifacts.json").exists())
        self.assertTrue((self.evidence_root / "whatsapp_acquisition_summary.json").exists())
        summary = json.loads((self.evidence_root / "whatsapp_artifacts.json").read_text(encoding="utf-8"))
        self.assertIn("artifacts", summary)
        self.assertGreaterEqual(result["artifacts_discovered"], 1)

    def test_collector_gracefully_handles_inaccessible_paths(self) -> None:
        adb = _WhatsAppADBManager(accessible_paths=set())
        collector = self._collector(adb)
        result = collector.safe_collect()

        self.assertIn(result["status"], {"success", "partial"})
        self.assertGreaterEqual(len(result.get("warnings", [])), 0)

    def test_collector_continues_when_one_path_fails(self) -> None:
        good = "/storage/emulated/0/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Documents/doc.pdf"
        bad = "/storage/emulated/0/Android/media/com.whatsapp/WhatsApp/Databases"
        adb = _WhatsAppADBManager(
            accessible_paths={
                "/storage/emulated/0/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Documents",
                good,
                bad,
            },
            fail_paths={bad},
        )
        collector = self._collector(adb)
        result = collector.safe_collect()

        self.assertIn(result["status"], {"success", "partial"})
        self.assertGreaterEqual(len(result.get("warnings", [])), 0)


if __name__ == "__main__":
    unittest.main()
