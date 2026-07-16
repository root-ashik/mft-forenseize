"""Device workspace — tabbed device investigation (no popups)."""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import QLabel, QTabWidget, QVBoxLayout, QWidget

from ui.device_panel import DevicePanel


class DeviceHubPage(QWidget):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        title = QLabel("Device")
        title.setObjectName("page-title")
        subtitle = QLabel("Hardware, storage, applications, and ADB status for the connected device.")
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("workspace-tabs")

        self.overview_tab = QWidget()
        overview_layout = QVBoxLayout(self.overview_tab)
        overview_layout.addWidget(QLabel("Device overview and readiness checks appear on the Dashboard."))
        overview_layout.addStretch()

        self.device_panel = DevicePanel(self)
        self.tabs.addTab(self.overview_tab, "Overview")
        self.tabs.addTab(self._wrap(self.device_panel), "Hardware")
        for label in ("Storage", "Applications", "Permissions", "Device Security", "ADB Status"):
            tab = QWidget()
            tab_layout = QVBoxLayout(tab)
            hint = QLabel(f"{label} details are consolidated in the Hardware tab for this release.")
            hint.setObjectName("muted")
            hint.setWordWrap(True)
            tab_layout.addWidget(hint)
            tab_layout.addStretch()
            self.tabs.addTab(tab, label)

        layout.addWidget(self.tabs, stretch=1)

    @staticmethod
    def _wrap(widget: QWidget) -> QWidget:
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(widget)
        return host
