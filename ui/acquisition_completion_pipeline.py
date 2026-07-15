"""Post-acquisition completion pipeline — main thread only (Phase 10.1.6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, TYPE_CHECKING

from core.evidence.legacy_migration import migrate_legacy_evidence_index
from core.evidence.manager import EvidenceManager
from core.utils.logger import get_logger
from database.case_manager import save_case
from ui.acquisition_completion_dialog import CompletionDialogData
from ui.acquisition_lifecycle import (
    ACQUISITION_COMPLETE,
    GENERATING_REPORTS,
    REFRESH_COMPLETE,
    REFRESHING_EVIDENCE_DATABASE,
    REPORTS_COMPLETE,
    log_lifecycle,
    log_lifecycle_error,
)

if TYPE_CHECKING:
    from ui.dashboard import DashboardWindow

logger = get_logger(__name__)

KNOWN_REPORT_FILES = (
    "coverage_report.json",
    "quality_report.json",
    "compatibility_report.json",
    "acquisition_summary.json",
    "capability_report.json",
    "acquisition_diagnostics.json",
)


@dataclass
class CompletionPipelineResult:
    dialog_data: CompletionDialogData
    refreshed: bool = False
    reports_verified: bool = False
    case_saved: bool = False
    errors: List[str] = field(default_factory=list)


def _collect_report_paths(device_root: Path) -> List[str]:
    paths: List[str] = []
    for name in KNOWN_REPORT_FILES:
        candidate = device_root / name
        if candidate.exists():
            paths.append(str(candidate))

    reports_dir = device_root / "reports"
    if reports_dir.is_dir():
        for child in sorted(reports_dir.rglob("*")):
            if child.is_file():
                paths.append(str(child))
    return paths


def verify_acquisition_reports(device_root: Path) -> tuple[List[str], List[str]]:
    """Verify on-disk acquisition reports. Returns (paths, warnings)."""
    warnings: List[str] = []
    paths = _collect_report_paths(device_root)
    if not paths:
        warnings.append("No acquisition report files were found on disk.")
    if not (device_root / "acquisition_summary.json").exists():
        warnings.append("acquisition_summary.json is missing.")
    return paths, warnings


def refresh_evidence_database(
    *,
    case_number: str,
    device_uid: str,
    device_root: Path,
    evidence_manager: EvidenceManager,
) -> int:
    """Refresh SQLite evidence records and return the current evidence count."""
    log_lifecycle(REFRESHING_EVIDENCE_DATABASE, f"case={case_number} device={device_uid}")
    imported = 0
    try:
        imported = migrate_legacy_evidence_index(
            case_number,
            device_uid,
            device_root,
            db_path=str(evidence_manager.db.db_path),
        )
    except Exception as exc:
        log_lifecycle_error(REFRESHING_EVIDENCE_DATABASE, exc)
        raise

    count = evidence_manager.repository.count(case_number=case_number, device_uid=device_uid)
    log_lifecycle(
        REFRESH_COMPLETE,
        f"records={count} imported={imported}",
    )
    return count


def refresh_dashboard_explorers(
    dashboard: "DashboardWindow",
    *,
    summary: Dict[str, Any],
    device_root: Path,
    evidence_count: int,
) -> None:
    """Refresh dashboard cards, device panel, and any open evidence viewer."""
    try:
        dashboard._update_results_card(summary)
    except Exception as exc:
        log_lifecycle_error("dashboard_results_card", exc)

    try:
        dashboard._update_coverage_display(summary.get("coverage_report", {}))
    except Exception as exc:
        log_lifecycle_error("dashboard_coverage", exc)

    try:
        dashboard._refresh_resume_banner()
    except Exception as exc:
        log_lifecycle_error("dashboard_resume_banner", exc)

    if dashboard.device_connected and dashboard.current_device_info:
        try:
            dashboard.device_panel.update_device_info(dashboard.current_device_info)
        except Exception as exc:
            log_lifecycle_error("device_explorer", exc)

    viewer = getattr(dashboard, "evidence_viewer", None)
    if viewer is not None:
        try:
            viewer.reload_evidence()
        except Exception as exc:
            log_lifecycle_error("evidence_viewer_refresh", exc)


def run_acquisition_completion_pipeline(
    dashboard: "DashboardWindow",
    *,
    case_number: str,
    device_uid: str,
    device_root: Path,
    result: Dict[str, Any],
    progress_callback: Optional[Callable[[int, str], None]] = None,
) -> CompletionPipelineResult:
    """Run the full post-acquisition sequence on the main thread."""

    def _emit_progress(percent: int, detail: str) -> None:
        if progress_callback:
            progress_callback(percent, detail)
        try:
            from PySide6.QtWidgets import QApplication

            app = QApplication.instance()
            if app is not None:
                app.processEvents()
        except Exception:
            pass

    log_lifecycle(ACQUISITION_COMPLETE, f"case={case_number} device={device_uid}")
    summary = result.get("summary") or {}
    warnings: List[str] = []
    errors: List[str] = []
    report_paths: List[str] = []
    evidence_count = 0
    case_saved = False
    reports_verified = False
    refreshed = False

    _emit_progress(95, "Verifying acquisition reports…")
    log_lifecycle(GENERATING_REPORTS)
    try:
        report_paths, report_warnings = verify_acquisition_reports(device_root)
        warnings.extend(report_warnings)
        reports_verified = bool(report_paths)
        log_lifecycle(REPORTS_COMPLETE, f"reports={len(report_paths)}")
    except Exception as exc:
        log_lifecycle_error(GENERATING_REPORTS, exc)
        errors.append(f"Report verification failed: {exc}")

    _emit_progress(97, "Refreshing evidence database…")
    try:
        evidence_count = refresh_evidence_database(
            case_number=case_number,
            device_uid=device_uid,
            device_root=device_root,
            evidence_manager=dashboard.evidence_manager,
        )
        refreshed = True
    except Exception as exc:
        errors.append(f"Evidence database refresh failed: {exc}")
        try:
            evidence_count = dashboard.evidence_manager.repository.count(
                case_number=case_number,
                device_uid=device_uid,
            )
        except Exception:
            evidence_count = 0

    _emit_progress(99, "Updating dashboard…")
    try:
        refresh_dashboard_explorers(
            dashboard,
            summary=summary,
            device_root=device_root,
            evidence_count=evidence_count,
        )
    except Exception as exc:
        log_lifecycle_error("dashboard_explorers", exc)
        errors.append(f"Dashboard refresh failed: {exc}")

    try:
        if dashboard.case_data:
            dashboard.case_data = save_case(dashboard.case_data)
            case_saved = True
    except Exception as exc:
        log_lifecycle_error("save_case", exc)
        errors.append(f"Case save failed: {exc}")

    _emit_progress(100, "Ready")
    warnings.extend(errors)
    dialog_data = CompletionDialogData(
        case_number=case_number,
        device_uid=device_uid,
        device_root=device_root,
        summary=summary,
        evidence_count=evidence_count,
        report_paths=report_paths,
        warnings=warnings,
    )
    return CompletionPipelineResult(
        dialog_data=dialog_data,
        refreshed=refreshed,
        reports_verified=reports_verified,
        case_saved=case_saved,
        errors=errors,
    )
