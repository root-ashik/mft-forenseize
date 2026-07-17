"""Regression tests for Phase 10.1.6 acquisition completion stability."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PySide6.QtWidgets import QApplication

from ui.acquisition_completion_dialog import AcquisitionCompletionDialog, CompletionAction, CompletionDialogData
from ui.connector_prompts import build_acquisition_success_message
from ui.acquisition_completion_pipeline import (
    run_acquisition_completion_pipeline,
    verify_acquisition_reports,
)
from ui.acquisition_lifecycle import (
    ACQUISITION_COMPLETE,
    GENERATING_REPORTS,
    REFRESHING_EVIDENCE_DATABASE,
    REPORTS_COMPLETE,
)
from ui.evidence_viewer_launcher import open_evidence_viewer_safe, validate_evidence_viewer_context


_APP = QApplication.instance() or QApplication([])


class _FakeRepository:
    def __init__(self, count: int = 0) -> None:
        self._count = count

    def count(self, **kwargs) -> int:
        return self._count


class _FakeEvidenceManager:
    def __init__(self, db_path: Path, count: int = 0) -> None:
        self.db = MagicMock()
        self.db.db_path = db_path
        self.repository = _FakeRepository(count)


class _FakeDashboard:
    def __init__(self, case_number: str, device_root: Path, db_path: Path) -> None:
        self.current_case = case_number
        self.case_data = {"case_number": case_number, "case_name": "Test"}
        self.device_connected = True
        self.current_device_info = {"serial": "ABC123"}
        self.evidence_manager = _FakeEvidenceManager(db_path, count=2)
        self.device_panel = MagicMock()
        self.evidence_viewer = None
        self._update_results_card = MagicMock()
        self._update_coverage_display = MagicMock()
        self._refresh_resume_banner = MagicMock()


class AcquisitionCompletionPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.case_number = "CASE-106"
        self.device_uid = "device_1"
        self.device_root = self.tmp / "cases" / self.case_number / "devices" / self.device_uid
        self.device_root.mkdir(parents=True)
        (self.device_root / "evidence_index.json").write_text("[]", encoding="utf-8")
        (self.device_root / "acquisition_summary.json").write_text("{}", encoding="utf-8")
        (self.device_root / "coverage_report.json").write_text("{}", encoding="utf-8")
        self.db_path = self.tmp / "test.db"
        self.db_path.write_text("", encoding="utf-8")

    def test_verify_acquisition_reports_finds_known_files(self) -> None:
        paths, warnings = verify_acquisition_reports(self.device_root)
        self.assertTrue(paths)
        self.assertTrue(any(path.endswith("coverage_report.json") for path in paths))
        self.assertFalse(any("missing" in warning.lower() for warning in warnings))

    @patch("ui.acquisition_completion_pipeline.save_case", return_value={"case_number": "CASE-106"})
    @patch("ui.acquisition_completion_pipeline.migrate_legacy_evidence_index", return_value=0)
    @patch("ui.acquisition_completion_pipeline.log_lifecycle")
    def test_pipeline_runs_without_terminating_application(
        self,
        mock_log,
        mock_migrate,
        mock_save_case,
    ) -> None:
        dashboard = _FakeDashboard(self.case_number, self.device_root, self.db_path)
        result = {
            "status": "success",
            "summary": {"files_acquired": 3, "coverage_report": {}, "quality_score": {"score": 90, "grade": "A"}},
        }

        with patch.object(sys, "exit", side_effect=AssertionError("application must not exit")):
            pipeline_result = run_acquisition_completion_pipeline(
                dashboard,
                case_number=self.case_number,
                device_uid=self.device_uid,
                device_root=self.device_root,
                result=result,
            )

        self.assertTrue(pipeline_result.refreshed)
        self.assertTrue(pipeline_result.reports_verified)
        self.assertEqual(pipeline_result.dialog_data.evidence_count, 2)
        mock_migrate.assert_called_once()
        mock_save_case.assert_called_once()
        logged_stages = [call.args[0] for call in mock_log.call_args_list]
        self.assertIn(ACQUISITION_COMPLETE, logged_stages)
        self.assertIn(GENERATING_REPORTS, logged_stages)
        self.assertIn(REPORTS_COMPLETE, logged_stages)
        self.assertIn(REFRESHING_EVIDENCE_DATABASE, logged_stages)

    @patch("ui.acquisition_completion_pipeline.save_case", side_effect=RuntimeError("save failed"))
    @patch("ui.acquisition_completion_pipeline.migrate_legacy_evidence_index", return_value=1)
    @patch("ui.acquisition_completion_pipeline.log_lifecycle")
    def test_pipeline_continues_when_save_case_fails(self, _mock_log, _mock_migrate, _mock_save) -> None:
        dashboard = _FakeDashboard(self.case_number, self.device_root, self.db_path)
        result = {"status": "success", "summary": {"files_acquired": 1}}

        pipeline_result = run_acquisition_completion_pipeline(
            dashboard,
            case_number=self.case_number,
            device_uid=self.device_uid,
            device_root=self.device_root,
            result=result,
        )

        self.assertTrue(pipeline_result.refreshed)
        self.assertTrue(any("save failed" in error for error in pipeline_result.errors))

    def test_completion_dialog_returns_selected_action(self) -> None:
        data = CompletionDialogData(
            case_number=self.case_number,
            device_uid=self.device_uid,
            device_root=self.device_root,
            summary={"files_acquired": 5},
            evidence_count=5,
            report_paths=[str(self.device_root / "coverage_report.json")],
        )
        dialog = AcquisitionCompletionDialog(data=data)
        dialog._choose(CompletionAction.OPEN_EVIDENCE_VIEWER)
        self.assertEqual(dialog.chosen_action(), CompletionAction.OPEN_EVIDENCE_VIEWER)

    @patch("ui.evidence_viewer_launcher.resolve_device_uid", return_value="ZA223HP4B6")
    @patch("ui.evidence_viewer_launcher.case_manager")
    @patch("ui.evidence_viewer_launcher.load_case", return_value={"case_number": "CASE-106"})
    @patch("ui.evidence_viewer_launcher.get_device_record", return_value={"device_id": 1})
    def test_validate_resolves_device_from_case_when_not_connected(
        self,
        _mock_device,
        _mock_case,
        mock_case_manager,
        _mock_resolve,
    ) -> None:
        mock_case_manager.cases_root = self.tmp / "cases"
        case_root = mock_case_manager.cases_root / self.case_number
        device_root = case_root / "devices" / "ZA223HP4B6"
        device_root.mkdir(parents=True, exist_ok=True)
        (device_root / "evidence_index.json").write_text(json.dumps([{"path": "evidence/a.jpg"}]), encoding="utf-8")

        with patch("ui.evidence_viewer_launcher.get_db") as mock_get_db:
            mock_get_db.return_value.db_path = self.db_path
            with patch("ui.evidence_viewer_launcher.EvidenceManager") as mock_manager:
                mock_manager.return_value.repository.count.return_value = 3486
                validation = validate_evidence_viewer_context(self.case_number, None)

        self.assertTrue(validation.ok)
        self.assertEqual(validation.resolved_device_uid, "ZA223HP4B6")
        self.assertEqual(validation.evidence_count, 3486)

    @patch("ui.evidence_viewer_launcher.case_manager")
    @patch("ui.evidence_viewer_launcher.load_case", return_value={"case_number": "CASE-106"})
    @patch("ui.evidence_viewer_launcher.get_device_record", return_value={"device_id": 1})
    def test_validate_evidence_viewer_context_requires_case_and_device(
        self,
        _mock_device,
        _mock_case,
        mock_case_manager,
    ) -> None:
        mock_case_manager.cases_root = self.tmp / "cases"
        case_root = mock_case_manager.cases_root / self.case_number
        device_root = case_root / "devices" / self.device_uid
        device_root.mkdir(parents=True, exist_ok=True)
        (device_root / "evidence_index.json").write_text(json.dumps([{"path": "evidence/a.jpg"}]), encoding="utf-8")

        with patch("ui.evidence_viewer_launcher.get_db") as mock_get_db:
            mock_get_db.return_value.db_path = self.db_path
            with patch("ui.evidence_viewer_launcher.EvidenceManager") as mock_manager:
                mock_manager.return_value.repository.count.return_value = 1
                validation = validate_evidence_viewer_context(self.case_number, self.device_uid)

        self.assertTrue(validation.ok)
        self.assertEqual(validation.evidence_count, 1)

    @patch("ui.evidence_viewer_launcher.EvidenceViewer")
    @patch("ui.evidence_viewer_launcher.validate_evidence_viewer_context")
    @patch("ui.evidence_viewer_launcher.log_lifecycle")
    def test_evidence_viewer_opens_after_validation(self, _mock_log, mock_validate, mock_viewer_cls) -> None:
        mock_validate.return_value = MagicMock(ok=True, warnings=[], evidence_count=3, db_path=self.db_path)
        viewer = MagicMock()
        mock_viewer_cls.return_value = viewer
        parent = MagicMock()

        opened_viewer, opened = open_evidence_viewer_safe(
            parent,
            case_number=self.case_number,
            device_uid=self.device_uid,
        )

        self.assertTrue(opened)
        self.assertIs(opened_viewer, viewer)
        viewer.show.assert_called_once()

    @patch("ui.evidence_viewer_launcher.EvidenceViewer", side_effect=RuntimeError("viewer init failed"))
    @patch("ui.evidence_viewer_launcher.validate_evidence_viewer_context")
    @patch("ui.evidence_viewer_launcher.QMessageBox.critical")
    @patch("ui.evidence_viewer_launcher.log_lifecycle")
    def test_evidence_viewer_init_failure_shows_error_and_stays_open(
        self,
        _mock_log,
        mock_critical,
        mock_validate,
        _mock_viewer,
    ) -> None:
        mock_validate.return_value = MagicMock(ok=True, warnings=[], evidence_count=1, db_path=self.db_path)
        parent = MagicMock()

        viewer, opened = open_evidence_viewer_safe(
            parent,
            case_number=self.case_number,
            device_uid=self.device_uid,
        )

        self.assertFalse(opened)
        self.assertIsNone(viewer)
        mock_critical.assert_called_once()

    @patch("ui.dashboard.QTimer")
    @patch("ui.dashboard.QMessageBox.critical")
    def test_wizard_failure_finalizes_without_exiting_application(self, _mock_critical, _mock_timer) -> None:
        from ui.acquisition_wizard import AcquisitionWizard
        from ui.dashboard import DashboardWindow

        dashboard = MagicMock(spec=DashboardWindow)
        dashboard.current_case = self.case_number
        dashboard.device_connected = True
        dashboard._append_log = MagicMock()
        dashboard.extract_btn = MagicMock()
        dashboard._finalize_acquisition_wizard = MagicMock()
        wizard = MagicMock(spec=AcquisitionWizard)

        with patch.object(sys, "exit", side_effect=AssertionError("application must not exit")):
            DashboardWindow._on_wizard_acquisition_finished(
                dashboard,
                {"status": "error", "error": "boom"},
                self.device_root,
                self.device_uid,
                wizard,
            )

        dashboard._finalize_acquisition_wizard.assert_called_once_with(wizard)
        dashboard.extract_btn.setEnabled.assert_called_once()

    @patch("ui.dashboard.QApplication.quit")
    @patch("ui.dashboard.open_evidence_viewer_safe")
    @patch("ui.dashboard.run_acquisition_completion_pipeline")
    @patch("ui.dashboard.AcquisitionCompletionDialog")
    def test_successful_completion_shows_dialog_and_can_start_second_acquisition(
        self,
        mock_dialog_cls,
        mock_pipeline,
        _mock_open_viewer,
        mock_quit,
    ) -> None:
        from ui.dashboard import DashboardWindow

        dashboard = MagicMock(spec=DashboardWindow)
        dashboard.current_case = self.case_number
        dashboard.device_connected = True
        dashboard._append_log = MagicMock()
        dashboard.extract_btn = MagicMock()
        dashboard._finalize_acquisition_wizard = MagicMock()
        dashboard._handle_completion_action = MagicMock()
        wizard = MagicMock()

        pipeline_data = CompletionDialogData(
            case_number=self.case_number,
            device_uid=self.device_uid,
            device_root=self.device_root,
            summary={"files_acquired": 4},
            evidence_count=4,
            report_paths=[str(self.device_root / "coverage_report.json")],
        )
        mock_pipeline.return_value = MagicMock(dialog_data=pipeline_data)

        dialog = MagicMock()
        dialog.exec.return_value = None
        dialog.chosen_action.return_value = CompletionAction.START_NEW_ACQUISITION
        mock_dialog_cls.return_value = dialog

        result = {"status": "success", "summary": {"files_acquired": 4}}
        with patch.object(sys, "exit", side_effect=AssertionError("application must not exit")):
            DashboardWindow._on_wizard_acquisition_finished(
                dashboard,
                result,
                self.device_root,
                self.device_uid,
                wizard,
            )

        mock_dialog_cls.assert_called_once()
        dialog.exec.assert_called_once()
        dashboard._finalize_acquisition_wizard.assert_called_once_with(wizard)
        dashboard._handle_completion_action.assert_called_once_with(CompletionAction.START_NEW_ACQUISITION)
        mock_quit.assert_not_called()

    @patch("ui.acquisition_wizard.build_acquisition_success_message", return_value=("Acquisition Complete", "Files acquired: 3"))
    @patch("ui.acquisition_wizard.AcquisitionWizard.accept")
    def test_wizard_does_not_auto_accept_on_completion_emit(self, mock_accept, mock_success_msg) -> None:
        from ui.acquisition_wizard import AcquisitionWizard

        wizard = AcquisitionWizard.__new__(AcquisitionWizard)
        wizard._acquisition_completed = False
        wizard._pending_result = None
        wizard._completion_ui_timer = MagicMock()
        wizard._stop_telemetry_controller = MagicMock()
        wizard._stop_completion_watch = MagicMock()
        wizard.manager = MagicMock()
        wizard.manager.should_prompt_connector_uninstall.return_value = False
        wizard.acquire_progress = MagicMock()
        wizard.acquire_status = MagicMock()
        wizard.acquire_success_title = MagicMock()
        wizard.acquire_success_body = MagicMock()
        wizard.acquire_success_panel = MagicMock()
        wizard.connector_post_panel = MagicMock()
        wizard.acquire_detail = MagicMock()
        wizard.acquire_detail.document.return_value.blockCount.return_value = 1
        wizard.back_btn = MagicMock()
        wizard.next_btn = MagicMock()
        wizard.cancel_btn = MagicMock()
        wizard.finish_btn = MagicMock()
        wizard.acquisition_finished = MagicMock()
        wizard.acquisition_finished.emit = MagicMock()
        wizard._trim_acquire_detail = MagicMock()
        wizard.setWindowTitle = MagicMock()

        result = {"status": "success", "summary": {"files_acquired": 3}}
        wizard._complete_acquisition_on_main_thread(result)

        mock_success_msg.assert_called_once_with(result)
        wizard.acquire_progress.setValue.assert_called_once_with(100)
        wizard.acquire_success_panel.show.assert_called_once()
        wizard.finish_btn.show.assert_called_once()
        wizard.acquisition_finished.emit.assert_not_called()
        mock_accept.assert_not_called()

    @patch("ui.acquisition_wizard.build_acquisition_success_message", return_value=("Acquisition Complete", "Files acquired: 1"))
    def test_wizard_shows_inline_connector_uninstall_after_success(self, mock_success_msg) -> None:
        from ui.acquisition_wizard import AcquisitionWizard

        wizard = AcquisitionWizard.__new__(AcquisitionWizard)
        wizard._acquisition_completed = False
        wizard._pending_result = None
        wizard._completion_ui_timer = MagicMock()
        wizard._stop_telemetry_controller = MagicMock()
        wizard._stop_completion_watch = MagicMock()
        wizard.manager = MagicMock()
        wizard.manager.should_prompt_connector_uninstall.return_value = True
        wizard.acquire_progress = MagicMock()
        wizard.acquire_status = MagicMock()
        wizard.acquire_success_title = MagicMock()
        wizard.acquire_success_body = MagicMock()
        wizard.acquire_success_panel = MagicMock()
        wizard.connector_post_panel = MagicMock()
        wizard.connector_post_status = MagicMock()
        wizard.acquire_detail = MagicMock()
        wizard.acquire_detail.document.return_value.blockCount.return_value = 1
        wizard.back_btn = MagicMock()
        wizard.next_btn = MagicMock()
        wizard.cancel_btn = MagicMock()
        wizard.finish_btn = MagicMock()
        wizard.acquisition_finished = MagicMock()
        wizard.acquisition_finished.emit = MagicMock()
        wizard._trim_acquire_detail = MagicMock()
        wizard.setWindowTitle = MagicMock()

        result = {"status": "success", "summary": {"files_acquired": 1}}
        wizard._complete_acquisition_on_main_thread(result)

        mock_success_msg.assert_called_once_with(result)
        wizard.connector_post_panel.show.assert_called_once()
        wizard.acquisition_finished.emit.assert_not_called()

    def test_build_acquisition_success_message_includes_summary(self) -> None:
        result = {
            "status": "success",
            "summary": {
                "files_acquired": 1200,
                "evidence_files": 800,
                "hashes_generated": 1200,
                "total_size": 1024 * 1024 * 50,
            },
        }
        title, text = build_acquisition_success_message(result)
        self.assertEqual(title, "Acquisition Complete")
        self.assertIn("1,200", text)
        self.assertIn("800", text)
        self.assertIn("50.0 MB", text)

    def test_build_acquisition_success_message_lists_stage_warnings(self) -> None:
        result = {
            "status": "success",
            "summary": {
                "files_acquired": 10,
                "stage_results": {
                    "instagram": {"status": "error", "error": "App not installed"},
                },
            },
        }
        title, text = build_acquisition_success_message(result)
        self.assertEqual(title, "Acquisition Complete (with warnings)")
        self.assertIn("instagram: App not installed", text)

    @patch("ui.acquisition_wizard.build_acquisition_success_message", return_value=("Acquisition Complete", "body"))
    def test_wizard_finish_emits_acquisition_finished(self, _mock_msg) -> None:
        from ui.acquisition_wizard import AcquisitionWizard

        wizard = AcquisitionWizard.__new__(AcquisitionWizard)
        wizard._acquisition_completed = True
        wizard._pending_result = {"status": "success", "summary": {"files_acquired": 1}}
        wizard.connector_post_panel = MagicMock()
        wizard.connector_post_panel.isVisible.return_value = False
        wizard.connector_uninstall_btn = MagicMock()
        wizard.acquisition_finished = MagicMock()
        wizard.acquisition_finished.emit = MagicMock()
        wizard.try_show_completion_from_disk = MagicMock(return_value=False)

        wizard._on_finish_clicked()
        wizard.acquisition_finished.emit.assert_called_once_with(wizard._pending_result)

    def test_completion_dialog_reports_generated_path_is_available(self) -> None:
        data = CompletionDialogData(
            case_number=self.case_number,
            device_uid=self.device_uid,
            device_root=self.device_root,
            summary={"files_acquired": 2},
            evidence_count=2,
            report_paths=[str(self.device_root / "coverage_report.json")],
        )
        dialog = AcquisitionCompletionDialog(data=data)
        self.assertEqual(dialog._data.report_paths[0], str(self.device_root / "coverage_report.json"))


if __name__ == "__main__":
    unittest.main()
