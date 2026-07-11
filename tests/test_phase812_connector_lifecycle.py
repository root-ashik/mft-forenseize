"""Phase 8.1.2 — Temporary Forensic Connector Lifecycle tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from core.connector.lifecycle import install_connector, is_connector_installed, uninstall_connector, record_skip_install
from core.connector.manager import ConnectorLifecycleManager
from core.connector.models import WorkflowCompletionState
from core.connector.persistence import load_connector_record, load_workflow_state, save_workflow_state
from core.connector.verification import can_uninstall_connector, update_workflow_from_engine_result
from core.debug.connector_resume import build_connector_crash_information
from core.extraction_manager import ExtractionManager


def _fake_adb_factory(*, installed: bool = False, export_files: list[str] | None = None):
    export_files = export_files or []

    def run_adb(args, timeout=30):
        cmd = " ".join(str(a) for a in args)
        if "pm list packages" in cmd:
            return f"package:com.mftpro.forensic.connector\n" if installed else ""
        if args and args[0] == "uninstall":
            return "Success"
        if args and args[0] == "install":
            return "Success"
        if "content query" in cmd:
            return "Row: 0 _id=1"
        if args and args[0] == "pull":
            local = Path(args[-1])
            local.parent.mkdir(parents=True, exist_ok=True)
            local.write_text("connector-data", encoding="utf-8")
            return ""
        if "test -e" in cmd or "ls " in cmd:
            return "exists" if export_files else ""
        if args and len(args) >= 3 and args[1] == "find":
            return "\n".join(export_files)
        return ""

    return run_adb


class ConnectorInstallSkipTests(unittest.TestCase):
    def test_never_auto_installs_without_investigator_choice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device_root = Path(tmp)
            result = install_connector(_fake_adb_factory(), device_root, investigator_choice="skip")
            self.assertEqual(result["status"], "skipped")
            record = load_connector_record(device_root)
            self.assertTrue(record.install_skipped)

    def test_skip_records_choice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device_root = Path(tmp)
            record_skip_install(device_root)
            record = load_connector_record(device_root)
            self.assertEqual(record.investigator_install_choice, "skip")


class ConnectorSessionAndCollectTests(unittest.TestCase):
    def test_collect_and_merge_when_not_installed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device_root = Path(tmp) / "devices" / "device_1"
            evidence_root = device_root / "evidence"
            evidence_root.mkdir(parents=True)
            evidence_index: list = []
            manager = ConnectorLifecycleManager(
                run_adb=_fake_adb_factory(installed=False),
                device_root=device_root,
                evidence_root=evidence_root,
                evidence_index=evidence_index,
                case_number="CASE-1",
                device_id="device_1",
            )
            result = manager.collect_and_merge()
            self.assertEqual(result["status"], "skipped")


class SafeUninstallTests(unittest.TestCase):
    def test_uninstall_blocked_when_workflow_incomplete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device_root = Path(tmp)
            save_workflow_state(device_root, WorkflowCompletionState(acquisition_status="success"))
            allowed, blockers = can_uninstall_connector(device_root)
            self.assertFalse(allowed)
            self.assertIn("evidence_transferred", blockers)

    def test_uninstall_allowed_after_full_workflow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device_root = Path(tmp)
            state = WorkflowCompletionState(
                evidence_transferred=True,
                hash_complete=True,
                database_registration_complete=True,
                parser_complete=True,
                timeline_complete=True,
                trail_complete=True,
                diagnostics_written=True,
                reports_written=True,
                case_finalized=True,
                acquisition_status="success",
            )
            save_workflow_state(device_root, state)
            allowed, blockers = can_uninstall_connector(device_root)
            self.assertTrue(allowed)
            self.assertEqual(blockers, [])

    def test_uninstall_after_complete_workflow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device_root = Path(tmp)
            record = load_connector_record(device_root)
            record.connector_installed = True
            from core.connector.persistence import save_connector_record

            save_connector_record(device_root, record)
            update_workflow_from_engine_result(
                device_root,
                {
                    "results": {"device_information": {}},
                    "integrity_verification": {"verified": 1},
                    "manifest": {"entries": 1},
                    "acquisition_run": {"id": 1},
                    "messaging": {"whatsapp": {}},
                    "timeline": {"new_events": 0},
                    "trails": {"trails_created": 0},
                    "quality_score": {"score": 80},
                    "acquisition_diagnostics": {"entries": 1},
                    "coverage_report": {"messaging": {}},
                },
                acquisition_status="success",
                evidence_count=3,
            )
            run_adb = _fake_adb_factory(installed=True)
            result = uninstall_connector(run_adb, device_root, investigator_choice="uninstall")
            self.assertTrue(result.get("connector_removed"))
            record = load_connector_record(device_root)
            self.assertTrue(record.connector_removed)


class ExtractionManagerConnectorTests(unittest.TestCase):
    def test_summary_includes_connector_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            case_path = Path(tmp) / "CASE-812"
            case_path.mkdir()
            adb = MagicMock()
            adb.run_adb = _fake_adb_factory(installed=False)
            manager = ExtractionManager(
                adb_manager=adb,
                case_path=str(case_path),
                device_id="device_1",
                case_number="CASE-812",
            )
            manager.prepare_connector("skip")
            manager.connector_manager.finalize_workflow({"results": {}}, "success")
            summary_path = manager.device_root / "acquisition_summary.json"
            summary = {
                "profile": "quick",
                **manager.connector_manager.summary_fields(),
            }
            manager._write_json(summary_path, summary)
            payload = json.loads(summary_path.read_text(encoding="utf-8"))
            self.assertIn("connector_installed", payload)
            self.assertIn("connector_removed", payload)
            self.assertFalse(payload["connector_installed"])


class CrashRecoveryTests(unittest.TestCase):
    def test_crash_never_auto_uninstall_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device_root = Path(tmp) / "devices" / "device_1"
            (device_root / "logs").mkdir(parents=True)
            (device_root / "acquisition_state.json").write_text(
                json.dumps({"profile": "full_logical", "stages": {"device_information": {"status": "running"}}}),
                encoding="utf-8",
            )
            (device_root / "logs" / "crash_report.json").write_text("{}", encoding="utf-8")
            record = load_connector_record(device_root)
            record.connector_installed = True
            from core.connector.persistence import save_connector_record

            save_connector_record(device_root, record)
            info = build_connector_crash_information(device_root, _fake_adb_factory(installed=True))
            self.assertIsNotNone(info)
            self.assertTrue(info.get("connector_still_installed"))


if __name__ == "__main__":
    unittest.main()
