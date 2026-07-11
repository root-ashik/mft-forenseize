"""Phase 7.1: Browser collector discovery and failure-handling tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.acquisition.base import CollectorContext
from core.acquisition.browser_artifacts_collector import BrowserArtifactsCollector
from core.acquisition.browser_collector import make_chromium_collector
from core.browser.chromium_config import CHROMIUM_PACKAGES
from tests.adb_test_helpers import (
    is_shell_du_command,
    parse_shell_exists_path,
    parse_shell_find_root,
    respond_shell_exists,
    respond_shell_find,
)


class _BrowserADBManager:
    def __init__(self, accessible_paths=None, fail_paths=None) -> None:
        self.accessible_paths = set(accessible_paths or [])
        self.fail_paths = set(fail_paths or [])

    def run_adb(self, command, timeout=None):
        args = command if isinstance(command, list) else command.split()
        text = " ".join(str(a) for a in args)
        if "echo $EXTERNAL_STORAGE" in text:
            return "/storage/emulated/0"
        exists_path = parse_shell_exists_path(args)
        if exists_path is not None:
            return respond_shell_exists(exists_path, self.accessible_paths)
        root = parse_shell_find_root(args)
        if root is not None:
            return respond_shell_find(root, self.accessible_paths)
        if is_shell_du_command(args):
            return "1\t/x"
        if args[0] == "pull":
            remote = args[1]
            if remote in self.fail_paths:
                raise RuntimeError("simulated permission denied")
            if remote not in self.accessible_paths and not any(
                remote.startswith(path) for path in self.accessible_paths
            ):
                raise RuntimeError("path not found")
            local_path = Path(args[2])
            local_path.parent.mkdir(parents=True, exist_ok=True)
            local_path.write_bytes(f"bytes-for-{Path(remote).name}".encode("utf-8"))
            return ""
        return ""


class BrowserCollectorTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_dir = Path(self._tmp.name)
        self.device_root = self.tmp_dir / "device"
        self.evidence_root = self.device_root / "evidence"
        self.evidence_root.mkdir(parents=True)
        self.evidence_index = []

    def _context(self, adb):
        return CollectorContext(
            adb_manager=adb,
            case_number="CASE-BR-1",
            device_id="DEV-BR-1",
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

    def test_chrome_collector_discovers_history_database(self) -> None:
        history = "/data/data/com.android.chrome/app_chrome/Default/History"
        adb = _BrowserADBManager(accessible_paths={history})
        collector = make_chromium_collector(self._context(adb), CHROMIUM_PACKAGES["com.android.chrome"])
        result = collector.collect()
        self.assertIn(result["status"], {"success", "partial"})
        summary_path = self.evidence_root / "chrome_acquisition.json"
        self.assertTrue(summary_path.exists())
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        self.assertIn("artifacts", summary)

    def test_browser_orchestrator_handles_inaccessible_paths(self) -> None:
        adb = _BrowserADBManager(accessible_paths=set())
        collector = BrowserArtifactsCollector(self._context(adb))
        result = collector.collect()
        self.assertIn(result["status"], {"success", "partial"})
        self.assertGreater(len(result["warnings"]), 0)

    def test_browser_orchestrator_continues_when_one_browser_fails(self) -> None:
        chrome_history = "/data/data/com.android.chrome/app_chrome/Default/History"
        firefox_places = "/data/data/org.mozilla.firefox/files/mozilla/places.sqlite"
        adb = _BrowserADBManager(accessible_paths={chrome_history, firefox_places})
        collector = BrowserArtifactsCollector(self._context(adb))
        result = collector.collect()
        self.assertIn(result["status"], {"success", "partial"})
        self.assertIn("chrome_browser", result["browser_results"])


if __name__ == "__main__":
    unittest.main()
