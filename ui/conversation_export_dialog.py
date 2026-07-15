"""Export options dialog for the Conversation Viewer."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QRadioButton,
    QVBoxLayout,
)


class ConversationExportDialog(QDialog):
    """Choose selected chat vs whole WhatsApp, then export format."""

    def __init__(self, *, has_selected_chat: bool, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export Conversations")
        self.setMinimumWidth(360)

        self.selected_chat_radio = QRadioButton("Selected chat")
        self.whole_whatsapp_radio = QRadioButton("Whole WhatsApp")
        self.selected_chat_radio.setChecked(True)
        self.selected_chat_radio.setEnabled(has_selected_chat)
        if not has_selected_chat:
            self.whole_whatsapp_radio.setChecked(True)

        self.format_combo = QComboBox(self)
        self._all_formats = [
            ("PDF", "pdf"),
            ("Excel", "excel"),
            ("JSON", "json"),
            ("CSV", "csv"),
        ]
        self._whole_formats = [
            ("PDF", "pdf"),
            ("Excel", "excel"),
        ]
        self._refresh_formats()

        self.selected_chat_radio.toggled.connect(self._refresh_formats)
        self.whole_whatsapp_radio.toggled.connect(self._refresh_formats)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.addWidget(QLabel("Export scope"))
        layout.addWidget(self.selected_chat_radio)
        layout.addWidget(self.whole_whatsapp_radio)
        layout.addWidget(QLabel("Format"))
        layout.addWidget(self.format_combo)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _refresh_formats(self) -> None:
        current = self.format_combo.currentData()
        self.format_combo.clear()
        options = self._whole_formats if self.whole_whatsapp_radio.isChecked() else self._all_formats
        for label, value in options:
            self.format_combo.addItem(label, value)
        if current is not None:
            index = self.format_combo.findData(current)
            if index >= 0:
                self.format_combo.setCurrentIndex(index)

    def export_whole_whatsapp(self) -> bool:
        return self.whole_whatsapp_radio.isChecked()

    def selected_format(self) -> str:
        return str(self.format_combo.currentData() or "pdf")
