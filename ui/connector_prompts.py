"""Investigator prompts for the MFT-Pro Forensic Connector lifecycle."""

from __future__ import annotations

from typing import Literal, Optional

from PySide6.QtWidgets import QMessageBox, QWidget


InstallChoice = Literal["install", "skip"]
UninstallChoice = Literal["uninstall", "keep"]
CrashChoice = Literal["resume", "remove", "dismiss"]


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
