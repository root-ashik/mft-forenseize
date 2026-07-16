"""Regression tests for acquisition path quoting and failure isolation."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from core.acquisition.base import BaseCollector, CollectorContext
from core.acquisition.discovery_inventory import build_discovery_inventory
from core.acquisition.shell_utils import (
    FAILURE_MISSING,
    FAILURE_PERMISSION_DENIED,
    FAILURE_SANDBOX_RESTRICTED,
    discovery_find_limits,
    quote_shell_path,
    run_shell_count_files,
    run_shell_find_files,
    shell_find_command,
)
from core.acquisition.whatsapp_collector import WhatsAppCollector
from tests.adb_test_helpers import is_shell_count_command, parse_shell_exists_path, parse_shell_find_root


class ShellUtilsTests(unittest.TestCase):
    def test_quote_paths_with_spaces(self) -> None:
        quoted = quote_shell_path("/sdcard/WhatsApp/Media/WhatsApp Images")
        self.assertIn("WhatsApp Images", quoted)
        self.assertTrue(quoted.startswith("'"))

    def test_shell_find_command_quotes_path(self) -> None:
        cmd = shell_find_command("/storage/emulated/0/WhatsApp Video")
        self.assertIn("WhatsApp Video", cmd)
        self.assertIn("'/", cmd)

    def test_discovery_find_limits_use_shallow_depth_for_media(self) -> None:
        depth, _ = discovery_find_limits("/sdcard/Telegram/Telegram Video")
        self.assertEqual(depth, 1)

    def test_run_shell_count_files_returns_count(self) -> None:
        adb = RobustADBMock(
            existing_paths={"/storage/emulated/0/Telegram/Telegram Video"},
            files_by_root={
                "/storage/emulated/0/Telegram/Telegram Video": [
                    "/storage/emulated/0/Telegram/Telegram Video/a.mp4",
                    "/storage/emulated/0/Telegram/Telegram Video/b.mp4",
                ]
            },
        )
        count, reason = run_shell_count_files(adb.run_adb, "/storage/emulated/0/Telegram/Telegram Video", 5)
        self.assertIsNone(reason)
        self.assertEqual(count, 2)


class RobustADBMock:
    def __init__(
        self,
        *,
        existing_paths=None,
        files_by_root=None,
        fail_find=None,
        fail_exists=None,
    ) -> None:
        self.existing_paths = set(existing_paths or [])
        self.files_by_root = files_by_root or {}
        self.fail_find = set(fail_find or [])
        self.fail_exists = set(fail_exists or [])
        self.calls: list[list[str]] = []

    def run_adb(self, command, timeout=None):
        self.calls.append(list(command) if isinstance(command, list) else command.split())
        args = self.calls[-1]

        exists_path = parse_shell_exists_path(args)
        if exists_path is not None:
            if exists_path in self.fail_exists:
                raise RuntimeError("permission denied")
            return "OK" if exists_path in self.existing_paths else ""

        root = parse_shell_find_root(args)
        if root is not None:
            if root in self.fail_find:
                raise RuntimeError("permission denied")
            if root.startswith("/data/data/"):
                raise RuntimeError("Permission denied")
            args_text = args[1] if len(args) == 2 else " ".join(args[1:])
            if is_shell_count_command(args):
                return str(len(self.files_by_root.get(root, [])))
            return "\n".join(self.files_by_root.get(root, []))

        if args[0] == "shell" and len(args) == 2 and args[1].startswith("du -sk"):
            return "1\t/path"
        if args[0] == "pull":
            remote = args[1]
            local = Path(args[2])
            local.parent.mkdir(parents=True, exist_ok=True)
            local.write_bytes(b"data")
            self.existing_paths.add(remote)
            return ""
        return ""


class PathWithSpacesTests(unittest.TestCase):
    def test_find_uses_quoted_shell_command(self) -> None:
        adb = RobustADBMock(
            existing_paths={"/storage/emulated/0/WhatsApp/Media/WhatsApp Images"},
            files_by_root={
                "/storage/emulated/0/WhatsApp/Media/WhatsApp Images": [
                    "/storage/emulated/0/WhatsApp/Media/WhatsApp Images/photo.jpg"
                ]
            },
        )
        files, reason = run_shell_find_files(adb.run_adb, "/storage/emulated/0/WhatsApp/Media/WhatsApp Images", 5)
        self.assertIsNone(reason)
        self.assertEqual(len(files), 1)
        find_calls = [call for call in adb.calls if parse_shell_find_root(call)]
        self.assertTrue(find_calls)
        self.assertEqual(len(find_calls[0]), 2)
        self.assertIn("WhatsApp Images", find_calls[0][1])


class MissingDirectoryTests(unittest.TestCase):
    def test_missing_path_returns_standard_reason(self) -> None:
        adb = RobustADBMock(existing_paths=set())
        files, reason = run_shell_find_files(adb.run_adb, "/storage/emulated/0/MissingFolder", 5)
        self.assertEqual(files, [])
        self.assertEqual(reason, FAILURE_MISSING)


class SandboxRestrictedTests(unittest.TestCase):
    def test_data_data_classified_as_sandbox_restricted(self) -> None:
        adb = RobustADBMock(existing_paths={"/data/data/com.whatsapp/databases"})
        files, reason = run_shell_find_files(adb.run_adb, "/data/data/com.whatsapp/databases", 5)
        self.assertEqual(files, [])
        self.assertEqual(reason, FAILURE_SANDBOX_RESTRICTED)

    def test_discovery_inventory_marks_sandbox_without_warning(self) -> None:
        adb = RobustADBMock(existing_paths=set())
        payload = build_discovery_inventory(adb.run_adb, "/storage/emulated/0", timeout=5)
        data_entry = next(entry for entry in payload["entries"] if entry["path"] == "/data/data")
        self.assertEqual(data_entry["reason_skipped"], FAILURE_SANDBOX_RESTRICTED)


class PartialCollectorFailureTests(unittest.TestCase):
    def test_safe_collect_returns_partial_on_exception(self) -> None:
        class FailingCollector(BaseCollector):
            name = "failing"
            label = "Failing"

            def collect(self):
                raise RuntimeError("permission denied")

        with tempfile.TemporaryDirectory() as tmp:
            device_root = Path(tmp) / "device"
            evidence_root = device_root / "evidence"
            evidence_root.mkdir(parents=True)
            evidence_index: list = []
            skipped: list = []

            ctx = CollectorContext(
                adb_manager=MagicMock(),
                case_number="CASE-R",
                device_id="DEV-R",
                device_root=device_root,
                evidence_root=evidence_root,
                run_adb=lambda *a, **k: "",
                log=lambda level, msg: msg,
                diagnostic=lambda *a, **k: "",
                write_log=lambda *a, **k: None,
                evidence_index=evidence_index,
                discovery_timeout=5,
                pull_timeout=5,
                report_artifact_skipped=lambda path, reason, collector: skipped.append((path, reason)),
            )
            result = FailingCollector(ctx).safe_collect()
            self.assertEqual(result["status"], "partial")
            self.assertEqual(result["error"], FAILURE_PERMISSION_DENIED)
            self.assertTrue(skipped)


class AcquisitionContinuesTests(unittest.TestCase):
    def test_whatsapp_collector_continues_after_missing_and_sandbox_paths(self) -> None:
        good_dir = "/storage/emulated/0/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Documents"
        good = f"{good_dir}/doc.pdf"
        adb = RobustADBMock(
            existing_paths={
                good_dir,
                good,
                "/storage/emulated/0/Missing",
                "/data/data/com.whatsapp/databases",
            },
            files_by_root={good_dir: [good]},
        )
        with tempfile.TemporaryDirectory() as tmp:
            device_root = Path(tmp) / "device"
            evidence_root = device_root / "evidence"
            evidence_root.mkdir(parents=True)
            evidence_index: list = []
            ctx = CollectorContext(
                adb_manager=adb,
                case_number="CASE-R",
                device_id="DEV-R",
                device_root=device_root,
                evidence_root=evidence_root,
                run_adb=adb.run_adb,
                log=lambda level, msg: msg,
                diagnostic=lambda *a, **k: "",
                write_log=lambda *a, **k: None,
                evidence_index=evidence_index,
                discovery_timeout=5,
                pull_timeout=5,
                storage_root="/storage/emulated/0",
            )
            result = WhatsAppCollector(ctx).safe_collect()
            self.assertIn(result["status"], {"success", "partial"})
            self.assertGreaterEqual(len(evidence_index), 1)

    def test_safe_collect_never_raises(self) -> None:
        class BoomCollector(BaseCollector):
            name = "boom"
            label = "Boom"

            def collect(self):
                raise RuntimeError("device offline")

        ctx = CollectorContext(
            adb_manager=MagicMock(),
            case_number="CASE-R",
            device_id="DEV-R",
            device_root=Path("."),
            evidence_root=Path("."),
            run_adb=lambda *a, **k: "",
            log=lambda level, msg: msg,
            diagnostic=lambda *a, **k: "",
            write_log=lambda *a, **k: None,
            evidence_index=[],
            discovery_timeout=5,
            pull_timeout=5,
        )
        result = BoomCollector(ctx).safe_collect()
        self.assertEqual(result["status"], "partial")


class DiagnosticsFailureReasonTests(unittest.TestCase):
    def test_diagnostics_normalizes_permission_denied(self) -> None:
        from core.acquisition.diagnostics import AcquisitionDiagnosticsCollector

        collector = AcquisitionDiagnosticsCollector("CASE-R", "DEV-R")
        collector.record_attempt(
            "/sdcard/file",
            success=False,
            failure_reason="permission denied accessing device storage",
            collector="media",
        )
        self.assertEqual(collector.artifacts[-1].failure_reason, FAILURE_PERMISSION_DENIED)


if __name__ == "__main__":
    unittest.main()
