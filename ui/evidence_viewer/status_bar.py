"""Bottom status bar for the Evidence Viewer."""

from __future__ import annotations

from typing import Any, Dict

from PySide6.QtWidgets import QLabel, QStatusBar

from ui.evidence_viewer.query_builder import format_file_size


class EvidenceStatusBar(QStatusBar):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.selected_label = QLabel("Selected: 0")
        self.displayed_label = QLabel("Displayed: 0")
        self.filtered_label = QLabel("Filtered: 0")
        self.size_label = QLabel("Evidence Size: 0 B")
        self.hash_label = QLabel("Hash Verified: 0")
        self.parser_label = QLabel("Parser Ready: 0")
        for widget in [
            self.selected_label,
            self.displayed_label,
            self.filtered_label,
            self.size_label,
            self.hash_label,
            self.parser_label,
        ]:
            self.addPermanentWidget(widget)

    def update_stats(
        self,
        *,
        selected_count: int,
        displayed_count: int,
        filtered_count: int,
        stats: Dict[str, Any],
    ) -> None:
        total_bytes = int(stats.get("total_bytes") or 0)
        hash_verified = int(stats.get("hash_verified_count") or 0)
        parser_ready = int(stats.get("parser_ready_count") or 0)
        self.selected_label.setText(f"Selected: {selected_count:,}")
        self.displayed_label.setText(f"Displayed: {displayed_count:,}")
        self.filtered_label.setText(f"Filtered: {filtered_count:,}")
        self.size_label.setText(f"Evidence Size: {format_file_size(total_bytes)}")
        self.hash_label.setText(f"Hash Verified: {hash_verified:,}")
        self.parser_label.setText(f"Parser Ready: {parser_ready:,}")
