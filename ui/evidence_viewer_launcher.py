"""Safe Evidence Viewer launch with pre-flight validation (Phase 10.1.6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, List, Optional

from PySide6.QtWidgets import QMessageBox, QWidget

from core.evidence.manager import EvidenceManager
from core.utils.logger import get_logger
from database.case_manager import case_manager, get_device_record, load_case
from database.mft_database import get_db
from ui.acquisition_lifecycle import (
    EVIDENCE_VIEWER_READY,
    LIFECYCLE_ERROR,
    OPENING_EVIDENCE_VIEWER,
    log_lifecycle,
    log_lifecycle_error,
)
from ui.device_resolver import discover_device_uids, resolve_device_uid
from ui.evidence_viewer import EvidenceViewer

logger = get_logger(__name__)


@dataclass
class EvidenceViewerValidation:
    ok: bool
    resolved_device_uid: Optional[str] = None
    case_root: Optional[Path] = None
    device_root: Optional[Path] = None
    db_path: Optional[Path] = None
    evidence_index_path: Optional[Path] = None
    thumbnail_root: Optional[Path] = None
    report_paths: List[str] = field(default_factory=list)
    evidence_count: int = 0
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


def _cases_root() -> Path:
    return case_manager.cases_root


def validate_evidence_viewer_context(
    case_number: str,
    device_uid: Optional[str],
    *,
    db_path: Optional[str] = None,
) -> EvidenceViewerValidation:
    """Verify case, device, database, index, thumbnails, and reports before opening."""
    result = EvidenceViewerValidation(ok=False)
    errors = result.errors
    warnings = result.warnings

    if not case_number:
        errors.append("No case number selected.")
        return result

    case_row = load_case(case_number)
    if not case_row:
        errors.append(f"Case '{case_number}' was not found in the case database.")

    case_root = _cases_root() / case_number
    result.case_root = case_root
    if not case_root.exists():
        errors.append(f"Case folder does not exist: {case_root}")

    resolved_device = resolve_device_uid(case_number, device_uid, db_path=db_path)
    result.resolved_device_uid = resolved_device

    device_root: Optional[Path] = None
    if resolved_device:
        device_root = case_root / "devices" / resolved_device
        result.device_root = device_root
        if not device_root.exists():
            warnings.append(f"Device folder does not exist: {device_root}")
    elif discover_device_uids(case_number, db_path=db_path):
        warnings.append("Multiple devices found — opening Evidence Viewer for all devices in this case.")
    elif device_uid:
        warnings.append(
            f"Device '{device_uid}' is not connected and no on-disk device folder was found. "
            "Evidence will be loaded from the database when available."
        )

    if case_row and resolved_device:
        device_row = get_device_record(case_number, resolved_device)
        if not device_row:
            warnings.append(f"Device '{resolved_device}' is not registered in the case database.")

    try:
        db_file = Path(db_path) if db_path else Path(get_db().db_path)
        result.db_path = db_file
        if not db_file.exists():
            errors.append(f"Evidence database does not exist: {db_file}")
    except Exception as exc:
        errors.append(f"Evidence database is unavailable: {exc}")

    index_path: Optional[Path] = None
    if device_root is not None:
        index_path = device_root / "evidence_index.json"
        result.evidence_index_path = index_path
        if not index_path.exists():
            warnings.append(f"Evidence index file is missing: {index_path}")

        report_candidates = [
            device_root / "coverage_report.json",
            device_root / "quality_report.json",
            device_root / "acquisition_summary.json",
            device_root / "reports",
        ]
        for candidate in report_candidates:
            if candidate.exists():
                result.report_paths.append(str(candidate))

    thumbnail_root = case_root / ".thumbnails"
    result.thumbnail_root = thumbnail_root
    try:
        thumbnail_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        warnings.append(f"Thumbnail cache could not be prepared: {exc}")

    if result.db_path and result.db_path.exists():
        try:
            repository = EvidenceManager(str(result.db_path)).repository
            result.evidence_count = repository.count(
                case_number=case_number,
                device_uid=resolved_device,
            )
            if result.evidence_count == 0 and resolved_device is None:
                result.evidence_count = repository.count(case_number=case_number)
        except Exception as exc:
            warnings.append(f"Could not query evidence database: {exc}")

    has_index = index_path is not None and index_path.exists()
    if result.evidence_count == 0 and not has_index:
        if discover_device_uids(case_number, db_path=db_path):
            warnings.append("No indexed evidence files yet, but device folders exist for this case.")
        else:
            errors.append(
                "No evidence has been acquired for this case yet. "
                "Connect a device and run acquisition first."
            )

    result.ok = not errors
    return result


def attach_evidence_viewer(
    parent: QWidget,
    host_layout: Any,
    *,
    case_number: str,
    device_uid: Optional[str],
    db_path: Optional[str] = None,
    focus_evidence_id: Optional[int] = None,
    focus_category: Optional[str] = None,
    focus_source: Optional[str] = None,
    existing_viewer: Optional[EvidenceViewer] = None,
) -> tuple[Optional[EvidenceViewer], bool]:
    """Create or refresh an Evidence Viewer embedded in a workspace host layout."""
    validation = validate_evidence_viewer_context(case_number, device_uid, db_path=db_path)
    if not validation.ok:
        detail = "\n".join(validation.errors)
        QMessageBox.critical(
            parent,
            "Evidence Explorer Unavailable",
            "The evidence section could not be opened.\n\n" + detail,
        )
        return existing_viewer, False

    resolved_device_uid = validation.resolved_device_uid
    try:
        if existing_viewer is not None:
            existing_viewer.case_number = case_number
            existing_viewer.device_uid = resolved_device_uid
            existing_viewer.reload_evidence()
            viewer = existing_viewer
        else:
            viewer = EvidenceViewer(
                case_number=case_number,
                device_uid=resolved_device_uid,
                db_path=str(validation.db_path) if validation.db_path else db_path,
                focus_evidence_id=focus_evidence_id,
                embedded=True,
            )
            central, status = viewer.detach_workspace_widget()
            host_layout.addWidget(central, stretch=1)
            host_layout.addWidget(status)
            viewer.hide()

        if focus_category:
            viewer.focus_investigation(focus_category, focus_source)
        viewer.set_workspace_mode(hide_category_nav=bool(focus_category), hide_stats=True)
        return viewer, True
    except Exception as exc:
        QMessageBox.critical(
            parent,
            "Evidence Explorer Error",
            f"The evidence section failed to initialize.\n\n{type(exc).__name__}: {exc}",
        )
        return existing_viewer, False


def open_evidence_viewer_safe(
    parent: QWidget,
    *,
    case_number: str,
    device_uid: Optional[str],
    db_path: Optional[str] = None,
    focus_evidence_id: Optional[int] = None,
    focus_category: Optional[str] = None,
    focus_source: Optional[str] = None,
    existing_viewer: Optional[EvidenceViewer] = None,
    embedded: bool = False,
    host_layout: Any = None,
) -> tuple[Optional[EvidenceViewer], bool]:
    """Validate and open or refresh the Evidence Viewer."""
    if embedded and host_layout is not None:
        return attach_evidence_viewer(
            parent,
            host_layout,
            case_number=case_number,
            device_uid=device_uid,
            db_path=db_path,
            focus_evidence_id=focus_evidence_id,
            focus_category=focus_category,
            focus_source=focus_source,
            existing_viewer=existing_viewer,
        )

    log_lifecycle(OPENING_EVIDENCE_VIEWER, f"case={case_number} device={device_uid or 'all'}")

    validation = validate_evidence_viewer_context(case_number, device_uid, db_path=db_path)
    if not validation.ok:
        detail = "\n".join(validation.errors)
        log_lifecycle(LIFECYCLE_ERROR, f"Evidence Viewer validation failed: {detail}")
        QMessageBox.critical(
            parent,
            "Evidence Viewer Unavailable",
            "The Evidence Viewer could not be opened.\n\n" + detail,
        )
        return existing_viewer, False

    resolved_device_uid = validation.resolved_device_uid
    try:
        if existing_viewer is not None and existing_viewer.isVisible():
            existing_viewer.case_number = case_number
            existing_viewer.device_uid = resolved_device_uid
            existing_viewer.reload_evidence()
            viewer = existing_viewer
        else:
            viewer = EvidenceViewer(
                case_number=case_number,
                device_uid=resolved_device_uid,
                db_path=str(validation.db_path) if validation.db_path else db_path,
                focus_evidence_id=focus_evidence_id,
            )
        if focus_category:
            viewer.focus_investigation(focus_category, focus_source)
        viewer.show()
        viewer.raise_()
        viewer.activateWindow()

        if validation.warnings:
            logger.warning("Evidence Viewer opened with warnings: %s", "; ".join(validation.warnings))

        log_lifecycle(EVIDENCE_VIEWER_READY, f"records={validation.evidence_count}")
        return viewer, True
    except Exception as exc:
        log_lifecycle_error(OPENING_EVIDENCE_VIEWER, exc)
        QMessageBox.critical(
            parent,
            "Evidence Viewer Error",
            "The Evidence Viewer failed to initialize.\n\n"
            f"{type(exc).__name__}: {exc}\n\n"
            "See the application log for the full traceback.",
        )
        return existing_viewer, False
