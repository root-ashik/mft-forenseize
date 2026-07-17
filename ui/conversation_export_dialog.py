"""Export options dialog for the Conversation Viewer."""

from __future__ import annotations

from ui.evidence_export_dialog import DataExportDialog


class ConversationExportDialog(DataExportDialog):
    """Choose selected chat vs whole app, then export format."""

    SCOPE_ALL_IN_APP = "all_in_app"

    def __init__(self, *, has_selected_chat: bool, parent=None) -> None:
        scopes: list[str] = []
        if has_selected_chat:
            scopes.append(DataExportDialog.SCOPE_SELECTED)
        scopes.append(self.SCOPE_ALL_IN_APP)
        super().__init__(
            available_scopes=scopes,
            default_scope=scopes[0],
            title="Export Conversations",
            scope_labels={
                DataExportDialog.SCOPE_SELECTED: "Selected chat",
                self.SCOPE_ALL_IN_APP: "All chats in app",
            },
            include_raw=False,
            parent=parent,
        )

    def export_whole_whatsapp(self) -> bool:
        return self.selected_scope() == self.SCOPE_ALL_IN_APP

    def _refresh_formats(self) -> None:
        current = self.format_combo.currentData()
        self.format_combo.clear()
        if self.export_whole_whatsapp():
            options = [("pdf", "pdf"), ("excel", "excel")]
        else:
            options = [("pdf", "pdf"), ("excel", "excel"), ("csv", "csv"), ("json", "json")]
        for _label, value in options:
            self.format_combo.addItem(self.FORMAT_LABELS.get(value, value.title()), value)
        if current is not None:
            index = self.format_combo.findData(current)
            if index >= 0:
                self.format_combo.setCurrentIndex(index)
