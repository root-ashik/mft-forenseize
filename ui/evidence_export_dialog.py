"""Export format and scope picker for evidence and investigation data exports."""

from __future__ import annotations

from typing import Dict, Optional

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QRadioButton,
    QVBoxLayout,
)


class DataExportDialog(QDialog):
    """Choose export scope and output format."""

    SCOPE_SELECTED = "selected"
    SCOPE_CURRENT_VIEW = "current_view"
    SCOPE_ENTIRE_CASE = "entire_case"
    SCOPE_ALL = "all"

    DEFAULT_SCOPE_LABELS = {
        SCOPE_SELECTED: "Selected item",
        SCOPE_CURRENT_VIEW: "Current filtered view",
        SCOPE_ENTIRE_CASE: "Entire case",
        SCOPE_ALL: "All data",
    }

    FORMAT_LABELS = {
        "csv": "CSV",
        "excel": "Excel",
        "pdf": "PDF",
        "json": "JSON",
        "raw": "Original file (binary copy)",
    }

    def __init__(
        self,
        *,
        available_scopes: list[str],
        default_scope: str,
        title: str = "Export",
        scope_labels: Optional[Dict[str, str]] = None,
        include_raw: bool = True,
        extra_formats: Optional[list[tuple[str, str]]] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(380)
        self._scope_buttons: dict[str, QRadioButton] = {}
        self._scope_labels = dict(self.DEFAULT_SCOPE_LABELS)
        if scope_labels:
            self._scope_labels.update(scope_labels)
        self._include_raw = include_raw
        self._extra_formats = extra_formats or []

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.addWidget(QLabel("Export scope"))
        for scope in available_scopes:
            radio = QRadioButton(self._scope_labels.get(scope, scope.replace("_", " ").title()))
            radio.setProperty("scope_key", scope)
            self._scope_buttons[scope] = radio
            layout.addWidget(radio)
            if scope == default_scope:
                radio.setChecked(True)
        if available_scopes and not any(button.isChecked() for button in self._scope_buttons.values()):
            next(iter(self._scope_buttons.values())).setChecked(True)

        layout.addWidget(QLabel("Format"))
        self.format_combo = QComboBox(self)
        layout.addWidget(self.format_combo)

        for button in self._scope_buttons.values():
            button.toggled.connect(lambda checked: self._refresh_formats() if checked else None)
        self._refresh_formats()

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _refresh_formats(self) -> None:
        current = self.format_combo.currentData()
        self.format_combo.clear()
        options = [("csv", "csv"), ("excel", "excel"), ("pdf", "pdf")]
        if self.selected_scope() == self.SCOPE_SELECTED and self._include_raw:
            options.append(("raw", "raw"))
        options.extend(self._extra_formats)
        for _label, value in options:
            self.format_combo.addItem(self.FORMAT_LABELS.get(value, value.title()), value)
        if current is not None:
            index = self.format_combo.findData(current)
            if index >= 0:
                self.format_combo.setCurrentIndex(index)

    def selected_scope(self) -> str:
        for scope, button in self._scope_buttons.items():
            if button.isChecked():
                return scope
        return next(iter(self._scope_buttons.keys()), self.SCOPE_CURRENT_VIEW)

    def selected_format(self) -> str:
        return str(self.format_combo.currentData() or "csv")


class EvidenceExportDialog(DataExportDialog):
    """Evidence Explorer export dialog (backward compatible)."""

    def __init__(
        self,
        *,
        available_scopes: list[str],
        default_scope: str,
        title: str = "Export Evidence",
        parent=None,
    ) -> None:
        scope_labels = {
            DataExportDialog.SCOPE_SELECTED: "Selected file",
            DataExportDialog.SCOPE_CURRENT_VIEW: "Current filtered view",
            DataExportDialog.SCOPE_ENTIRE_CASE: "Entire case",
        }
        super().__init__(
            available_scopes=available_scopes,
            default_scope=default_scope,
            title=title,
            scope_labels=scope_labels,
            include_raw=True,
            parent=parent,
        )
