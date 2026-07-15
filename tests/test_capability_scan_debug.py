"""Capability scan debug and lightweight scan tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from core.acquisition.capability_scan import run_capability_scan, write_capability_report
from core.acquisition.capability_scan_debug import CapabilityScanDebugger, write_capability_scan_debug


class CapabilityScanDebuggerTests(unittest.TestCase):
    def test_step_timing_recorded(self) -> None:
        debugger = CapabilityScanDebugger()

        def fast_step() -> str:
            return "ok"

        result = debugger.run_step("detect_device", fast_step)
        self.assertEqual(result, "ok")
        snapshot = debugger.snapshot()
        self.assertIn("detect_device", snapshot["completed_steps"])
        self.assertEqual(snapshot["steps"][0]["status"], "completed")

    def test_optional_step_returns_none_on_failure(self) -> None:
        debugger = CapabilityScanDebugger()

        def bad_step() -> None:
            raise RuntimeError("adb timeout")

        result = debugger.run_step("storage_discovery", bad_step, optional=True)
        self.assertIsNone(result)
        self.assertEqual(debugger.failed_step, "storage_discovery")
        self.assertIn("adb timeout", debugger.exception or "")

    def test_write_debug_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = {"completed_steps": ["detect_device"], "failed_step": None}
            path = write_capability_scan_debug(root, payload)
            self.assertTrue(path.exists())
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["completed_steps"], ["detect_device"])


class LightweightCapabilityScanTests(unittest.TestCase):
    def test_scan_returns_partial_on_profile_failure(self) -> None:
        call_count = {"n": 0}

        def fake_adb(command, timeout=None):
            call_count["n"] += 1
            cmd = _format(command)
            if cmd == "devices":
                return "List of devices attached\nABC\tdevice"
            if "pm list packages" in cmd:
                return "package:com.whatsapp"
            if cmd.endswith("echo $EXTERNAL_STORAGE") or "echo $EXTERNAL_STORAGE" in cmd:
                return "/storage/emulated/0"
            if "getprop ro.product.manufacturer" in cmd:
                raise RuntimeError("getprop failed")
            if "getprop" in cmd:
                return ""
            if "echo OK" in cmd:
                return "OK"
            if "pm list users" in cmd:
                return "UserInfo{0:Owner:13}"
            if "mount" in cmd:
                return "/dev/fuse /storage/emulated/0 fuse rw"
            if cmd.endswith("ls /storage"):
                return "emulated"
            return ""

        with tempfile.TemporaryDirectory() as tmp:
            report = run_capability_scan(
                fake_adb,
                investigation_type="chat_investigation",
                timeout=15,
                device_root=tmp,
            )
            self.assertEqual(report["scan_mode"], "shallow")
            self.assertIn("messaging", report)
            self.assertTrue(report["messaging"]["whatsapp"]["packages"]["whatsapp"]["installed"])
            self.assertGreaterEqual(report["total_estimated_files"], 0)
            debug = report["capability_scan_debug"]
            self.assertIn("detect_device", debug["completed_steps"])
            self.assertTrue((Path(tmp) / "capability_scan_debug.json").exists())

    def test_scan_does_not_use_path_without_import(self) -> None:
        """Regression: Path must be defined at module level for deep probe helpers."""
        from core.acquisition import capability_scan as module

        self.assertTrue(hasattr(module, "Path"))
        self.assertIs(module.Path, Path)

    def test_write_capability_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = write_capability_report(tmp, {"scan_mode": "lightweight"})
            self.assertTrue(path.exists())


def _format(command) -> str:
    if isinstance(command, (list, tuple)):
        return " ".join(str(part) for part in command)
    return str(command)


if __name__ == "__main__":
    unittest.main()
