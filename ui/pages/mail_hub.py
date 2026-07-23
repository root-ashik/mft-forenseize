"""Mail workspace hub — import and open forensic mail viewer."""

from __future__ import annotations

from typing import Callable, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


class MailHubPage(QWidget):
    import_requested = Signal()
    import_folder_requested = Signal()
    import_path_requested = Signal(str)
    viewer_requested = Signal()
    open_source_requested = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._viewer_factory: Optional[Callable[[], QWidget]] = None
        self.setAcceptDrops(True)
        self.stack = QStackedWidget(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stack)

        picker = QWidget()
        picker_layout = QVBoxLayout(picker)
        picker_layout.setSpacing(14)
        title = QLabel("Mail Investigation")
        title.setObjectName("page-title")
        subtitle = QLabel(
            "Import multiple MBOX, EML, MSG, or ZIP archives. Each import is kept separate — "
            "pick a source below to browse, or import more mail."
        )
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        picker_layout.addWidget(title)
        picker_layout.addWidget(subtitle)

        self.sources_card = QFrame()
        self.sources_card.setObjectName("card")
        sources_layout = QVBoxLayout(self.sources_card)
        sources_layout.setContentsMargins(24, 18, 24, 18)
        sources_layout.addWidget(QLabel("Imported Mail Sources"))
        self.sources_table = QTableWidget(0, 3)
        self.sources_table.setHorizontalHeaderLabels(["Source", "Messages", "Action"])
        self.sources_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.sources_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.sources_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.sources_table.setShowGrid(False)
        self.sources_table.verticalHeader().setVisible(False)
        self.sources_table.cellClicked.connect(self._on_source_cell_clicked)
        self.sources_table.itemDoubleClicked.connect(self._open_selected_source)
        sources_layout.addWidget(self.sources_table)
        self.no_sources_label = QLabel("No mail indexed yet — import your first archive below.")
        self.no_sources_label.setObjectName("muted")
        self.no_sources_label.setWordWrap(True)
        sources_layout.addWidget(self.no_sources_label)
        picker_layout.addWidget(self.sources_card)

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 22, 24, 22)
        card_layout.setSpacing(12)
        card_layout.addWidget(QLabel("Forensic email evidence — read-only, hashed, timeline-integrated."))
        drop_hint = QLabel(
            "Supported: MBOX, EML, MSG, ZIP, MHTML — or drop a Maildir / export folder here."
        )
        drop_hint.setObjectName("muted")
        drop_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        drop_hint.setWordWrap(True)
        card_layout.addWidget(drop_hint)
        row = QHBoxLayout()
        import_btn = QPushButton("Import Mail File")
        import_btn.setObjectName("primary-btn")
        import_btn.clicked.connect(self.import_requested.emit)
        folder_btn = QPushButton("Import Folder")
        folder_btn.setObjectName("action-btn")
        folder_btn.clicked.connect(self.import_folder_requested.emit)
        open_btn = QPushButton("Browse All Mail")
        open_btn.setObjectName("action-btn")
        open_btn.clicked.connect(self.viewer_requested.emit)
        row.addWidget(import_btn)
        row.addWidget(folder_btn)
        row.addWidget(open_btn)
        row.addStretch()
        card_layout.addLayout(row)
        self.indexed_label = QLabel("")
        self.indexed_label.setObjectName("muted")
        self.indexed_label.setWordWrap(True)
        card_layout.addWidget(self.indexed_label)
        picker_layout.addWidget(card)
        picker_layout.addStretch()
        self.stack.addWidget(picker)

        self.viewer_host = QWidget()
        self.viewer_layout = QVBoxLayout(self.viewer_host)
        self.viewer_layout.setContentsMargins(0, 0, 0, 0)
        self.stack.addWidget(self.viewer_host)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path:
                self.import_path_requested.emit(path)
                event.acceptProposedAction()
                return

    def set_viewer_factory(self, factory: Callable[[], QWidget]) -> None:
        self._viewer_factory = factory

    def set_import_sources(self, sources: List[Dict[str, object]], *, total_count: int = 0) -> None:
        self.sources_table.setRowCount(len(sources))
        self.sources_table.setVisible(bool(sources))
        self.no_sources_label.setVisible(not sources)
        for row_index, source in enumerate(sources):
            label = str(source.get("display_name") or source.get("import_key") or "Imported Mail")
            count = int(source.get("message_count") or 0)
            import_key = str(source.get("import_key") or "legacy")
            name_item = QTableWidgetItem(label)
            name_item.setData(Qt.ItemDataRole.UserRole, import_key)
            self.sources_table.setItem(row_index, 0, name_item)
            self.sources_table.setItem(row_index, 1, QTableWidgetItem(f"{count:,}"))
            open_btn = QPushButton("Open")
            open_btn.setObjectName("action-btn")
            open_btn.setFixedHeight(32)
            open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            open_btn.clicked.connect(lambda _checked=False, key=import_key: self.open_source_requested.emit(key))
            self.sources_table.setCellWidget(row_index, 2, open_btn)
            self.sources_table.setRowHeight(row_index, 44)
        if total_count:
            self.indexed_label.setText(f"{total_count:,} total message(s) indexed across {len(sources)} source(s).")
        else:
            self.indexed_label.setText("No mail indexed yet — import MBOX, EML, MSG, or a mail folder.")

    def _import_key_for_row(self, row: int) -> Optional[str]:
        if row < 0:
            return None
        item = self.sources_table.item(row, 0)
        if item is None:
            return None
        import_key = item.data(Qt.ItemDataRole.UserRole)
        return str(import_key) if import_key else None

    def _on_source_cell_clicked(self, row: int, column: int) -> None:
        if column == 2:
            return
        import_key = self._import_key_for_row(row)
        if import_key:
            self.open_source_requested.emit(import_key)

    def _open_selected_source(self) -> None:
        import_key = self._import_key_for_row(self.sources_table.currentRow())
        if import_key:
            self.open_source_requested.emit(import_key)

    def show_picker(self) -> None:
        self.stack.setCurrentIndex(0)

    def show_viewer(self) -> None:
        if self._viewer_factory is None:
            return
        self.stack.setCurrentIndex(1)
        while self.viewer_layout.count():
            item = self.viewer_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
        self.viewer_layout.addWidget(self._viewer_factory())
