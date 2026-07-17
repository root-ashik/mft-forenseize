from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ui.branding import VISIBLE_ABOUT_LINES, VISIBLE_APP_NAME, VISIBLE_APP_TAGLINE, apply_brand_title
from ui.developer_signature import maybe_show_developer_signature


class SettingsView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)

        title = QLabel("Settings")
        title.setObjectName("page-title")
        subtitle = QLabel("Configure forensic workspace preferences and tool paths.")
        subtitle.setObjectName("subtitle")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        tabs = QTabWidget(self)
        tabs.addTab(self._general_tab(), "General")
        tabs.addTab(self._adb_tab(), "ADB Configuration")
        tabs.addTab(self._storage_tab(), "Evidence Storage")
        tabs.addTab(self._theme_tab(), "Theme")
        tabs.addTab(self._about_tab(), "About")
        layout.addWidget(tabs, stretch=1)

    def _card(self, title_text):
        card = QFrame(self)
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(14)
        title = QLabel(title_text)
        title.setObjectName("section-title")
        layout.addWidget(title)
        return card, layout

    def _general_tab(self):
        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        card, card_layout = self._card("General")
        card_layout.addWidget(QCheckBox("Open last case on startup"))
        card_layout.addWidget(QCheckBox("Confirm before acquisition"))
        card_layout.addWidget(QCheckBox("Show custody event notifications"))
        recover_btn = QPushButton("Recover Stuck UI")
        recover_btn.setToolTip("Close frozen dialogs and re-enable buttons without restarting MFT-Pro")
        recover_btn.clicked.connect(self._recover_stuck_ui)
        card_layout.addWidget(recover_btn)
        layout.addWidget(card)
        layout.addStretch()
        return tab

    def _recover_stuck_ui(self) -> None:
        dashboard = self.parent()
        while dashboard is not None and not hasattr(dashboard, "recover_stuck_ui"):
            dashboard = dashboard.parent()
        if dashboard is not None and hasattr(dashboard, "recover_stuck_ui"):
            dashboard.recover_stuck_ui()

    def _adb_tab(self):
        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        card, card_layout = self._card("ADB Configuration")
        row = QHBoxLayout()
        self.adb_path_input = QLineEdit()
        self.adb_path_input.setPlaceholderText("Select adb executable path")
        browse_btn = QPushButton("Browse")
        browse_btn.clicked.connect(self._select_adb_path)
        row.addWidget(self.adb_path_input)
        row.addWidget(browse_btn)
        card_layout.addLayout(row)
        card_layout.addWidget(QCheckBox("Verify ADB authorization before acquisition"))
        layout.addWidget(card)
        layout.addStretch()
        return tab

    def _storage_tab(self):
        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        card, card_layout = self._card("Evidence Storage")
        storage_path = QLineEdit()
        storage_path.setPlaceholderText("Default evidence storage path")
        card_layout.addWidget(storage_path)
        card_layout.addWidget(QCheckBox("Create device-specific evidence folders"))
        card_layout.addWidget(QCheckBox("Keep acquisition logs with device evidence"))
        layout.addWidget(card)
        layout.addStretch()
        return tab

    def _theme_tab(self):
        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        card, card_layout = self._card("Theme Preview")
        mode = QComboBox()
        mode.addItems(["Forensic Dark", "High Contrast"])
        card_layout.addWidget(mode)
        preview = QLabel(f"{VISIBLE_APP_NAME} forensic dark theme")
        preview.setObjectName("badge")
        card_layout.addWidget(preview)
        layout.addWidget(card)
        layout.addStretch()
        return tab

    def _about_tab(self):
        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        card, card_layout = self._card("About")
        about_title = QLabel()
        apply_brand_title(about_title, size_pt=24)
        card_layout.addWidget(about_title)
        about = QLabel("\n".join(VISIBLE_ABOUT_LINES))
        about.setObjectName("subtitle")
        card_layout.addWidget(about)
        search_row = QHBoxLayout()
        self.hidden_search = QLineEdit()
        self.hidden_search.setPlaceholderText("Search settings…")
        self.hidden_search.returnPressed.connect(self._on_hidden_search)
        search_row.addWidget(self.hidden_search)
        card_layout.addLayout(search_row)
        layout.addWidget(card)
        layout.addStretch()
        return tab

    def _on_hidden_search(self) -> None:
        maybe_show_developer_signature(self, self.hidden_search.text())
        self.hidden_search.clear()

    def _select_adb_path(self):
        path, _selected_filter = QFileDialog.getOpenFileName(self, "Select ADB Executable")
        if path:
            self.adb_path_input.setText(path)
