"""Investigator prompts for the MFT-Pro Forensic Connector lifecycle."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Tuple

from PySide6.QtWidgets import QMessageBox, QWidget


InstallChoice = Literal["install", "skip"]
UninstallChoice = Literal["uninstall", "keep"]
CrashChoice = Literal["resume", "remove", "dismiss"]


def _format_bytes(size_bytes: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    size = float(max(size_bytes, 0))
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _collect_stage_warnings(result: Dict[str, Any]) -> List[str]:
    summary = result.get("summary") or {}
    stage_results = summary.get("stage_results") or result.get("results") or {}
    warnings: List[str] = []
    for stage_name, stage_result in stage_results.items():
        if not isinstance(stage_result, dict):
            continue
        status = str(stage_result.get("status") or "").lower()
        if status not in {"error", "partial", "failed"}:
            continue
        detail = stage_result.get("error") or stage_result.get("message") or status
        warnings.append(f"{stage_name}: {detail}")
    return warnings


def build_acquisition_success_message(result: Dict[str, Any]) -> Tuple[str, str]:
    """Build title and body text for the post-acquisition success dialog."""
    summary = result.get("summary") or {}
    files_acquired = int(summary.get("files_acquired") or 0)
    evidence_records = int(summary.get("evidence_files") or summary.get("evidence_registered") or 0)
    hash_entries = int(summary.get("hashes_generated") or summary.get("hash_count") or 0)
    total_size = int(summary.get("total_size") or 0)
    stage_warnings = _collect_stage_warnings(result)

    lines = [
        "Evidence has been collected, hashed, and registered for this device.",
        "",
        f"Files acquired: {files_acquired:,}",
        f"Evidence records: {evidence_records:,}",
        f"Hash entries: {hash_entries:,}",
        f"Total size: {_format_bytes(total_size)}",
    ]
    if stage_warnings:
        lines.extend(["", "Some stages reported issues (acquisition continued):", *stage_warnings[:8]])
        if len(stage_warnings) > 8:
            lines.append(f"…and {len(stage_warnings) - 8} more")

    title = "Acquisition Complete"
    if stage_warnings:
        title = "Acquisition Complete (with warnings)"
    return title, "\n".join(lines)


def show_acquisition_success(parent: Optional[QWidget], result: Dict[str, Any]) -> None:
    """Show a clear success summary before any follow-up prompts."""
    title, text = build_acquisition_success_message(result)
    stage_warnings = _collect_stage_warnings(result)
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning if stage_warnings else QMessageBox.Icon.Information)
    box.setWindowTitle(title)
    box.setText("Acquisition completed successfully.")
    box.setInformativeText(text)
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    box.setDefaultButton(QMessageBox.StandardButton.Ok)
    box.exec()


def prompt_connector_uninstall(parent: Optional[QWidget] = None) -> UninstallChoice:
    """Post-acquisition: ask whether to uninstall the temporary connector."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle("Remove MFT-Pro Connector")
    box.setText(
        "MFT-Pro Connector was installed temporarily for this acquisition.\n\n"
        "Would you like to uninstall it from the device?"
    )
    uninstall_btn = box.addButton("Uninstall Connector", QMessageBox.ButtonRole.AcceptRole)
    keep_btn = box.addButton("Keep Installed", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(uninstall_btn)
    box.exec()
    if box.clickedButton() == keep_btn:
        return "keep"
    return "uninstall"


def prompt_connector_crash_recovery(parent: Optional[QWidget] = None) -> CrashChoice:
    """After a failed acquisition when the connector is still on the device."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle("Incomplete Acquisition")
    box.setText(
        "The previous acquisition did not complete successfully.\n\n"
        "The MFT-Pro Connector is still installed on the device.\n\n"
        "Would you like to resume the acquisition or remove the connector?"
    )
    resume_btn = box.addButton("Resume Acquisition", QMessageBox.ButtonRole.AcceptRole)
    remove_btn = box.addButton("Remove Connector", QMessageBox.ButtonRole.DestructiveRole)
    dismiss_btn = box.addButton("Dismiss", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(resume_btn)
    box.exec()
    clicked = box.clickedButton()
    if clicked == remove_btn:
        return "remove"
    if clicked == resume_btn:
        return "resume"
    return "dismiss"
