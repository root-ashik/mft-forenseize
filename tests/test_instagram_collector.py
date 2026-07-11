"""Phase 6.4: Instagram collector tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.acquisition.base import CollectorContext
from core.acquisition.instagram_collector import InstagramCollector
from tests.adb_test_helpers import (
    is_shell_du_command,
    parse_shell_exists_path,
    parse_shell_find_root,
    respond_shell_exists,
    respond_shell_find,
)
from tests.adb_test_helpers import (
    is_shell_du_command,
    parse_shell_exists_path,
    parse_shell_find_root,
    respond_shell_exists,
    respond_shell_find,
)


class _InstagramADB:
    def __init__(self, accessible_paths=None, fail_paths=None):
        self.accessible_paths = set(accessible_paths or [])
        self.fail_paths = set(fail_paths or [])

    def run_adb(self, command, timeout=None):
        args = command if isinstance(command, list) else command.split()
        if "echo $EXTERNAL_STORAGE" in " ".join(str(a) for a in args):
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
            if args[1] in self.fail_paths:
                raise RuntimeError("denied")
            local = Path(args[2])
            local.parent.mkdir(parents=True, exist_ok=True)
            local.write_bytes(b"x")
            return ""
        return ""


class InstagramCollectorTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.evidence_root = Path(self._tmp.name) / "evidence"
        self.evidence_root.mkdir(parents=True)

    def _collector(self, adb) -> InstagramCollector:
        return InstagramCollector(
            CollectorContext(
                adb_manager=adb,
                case_number="CASE-IG",
                device_id="DEV-IG",
                device_root=Path(self._tmp.name),
                evidence_root=self.evidence_root,
                run_adb=adb.run_adb,
                log=lambda *a: None,
                diagnostic=lambda *a, **k: "",
                write_log=lambda *a: None,
                evidence_index=[],
                discovery_timeout=5,
                pull_timeout=5,
                storage_root="/storage/emulated/0",
            )
        )

    def test_collector_discovers_accessible_artifacts(self) -> None:
        path = "/storage/emulated/0/Android/media/com.instagram.android/Instagram/Instagram Images/p.jpg"
        result = self._collector(_InstagramADB({path})).collect()
        self.assertIn(result["status"], {"success", "partial"})
        self.assertTrue((self.evidence_root / "instagram_acquisition.json").exists())

    def test_collector_handles_inaccessible_paths(self) -> None:
        result = self._collector(_InstagramADB()).collect()
        self.assertGreater(len(result["artifacts_inaccessible"]), 0)

    def test_collector_continues_when_one_path_fails(self) -> None:
        good = "/storage/emulated/0/Android/media/com.instagram.android/Instagram/Instagram Direct/msg.bin"
        bad = "/data/data/com.instagram.android/databases"
        result = self._collector(_InstagramADB({good}, {bad})).collect()
        self.assertIn(result["status"], {"success", "partial"})


if __name__ == "__main__":
    unittest.main()
