import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGroupBox,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.evidence_manager import get_evidence_by_case, get_evidence_by_device


EVIDENCE_CATEGORIES = [
    "Applications",
    "Contacts",
    "Call Logs",
    "SMS",
    "Accounts",
    "Device Information",
    "Browser Artifacts",
    "WhatsApp Chats",
    "WhatsApp Images",
    "WhatsApp Videos",
    "WhatsApp Audio",
    "WhatsApp Documents",
    "WhatsApp Databases",
    "Images",
    "Videos",
    "Audio",
    "Documents",
    "Downloads",
    "Timeline",
    "Hashes",
    "Logs",
]

IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp", "gif", "bmp", "tif", "tiff", "heic"}
VIDEO_EXTENSIONS = {"mp4", "mov", "avi", "mkv", "m4v", "3gp", "webm"}
AUDIO_EXTENSIONS = {"mp3", "wav", "m4a", "aac", "flac", "ogg", "amr"}
DATABASE_EXTENSIONS = {"db", "sqlite", "sqlite3", "db3"}
TEXT_EXTENSIONS = {"txt", "log", "json", "csv", "xml", "md", "html", "htm"}
DOCUMENT_EXTENSIONS = {
    "pdf",
    "doc",
    "docx",
    "xls",
    "xlsx",
    "ppt",
    "pptx",
    "rtf",
    "odt",
    "ods",
    "odp",
}
APK_EXTENSIONS = {"apk", "apks", "xapk"}


def classify_evidence_category(path: str, file_type: str) -> str:
    suffix = (file_type or Path(path or "").suffix.lower().lstrip(".")).lower()
    normalized_path = str(path or "").lower()

    if "whatsapp" in normalized_path:
        if suffix in IMAGE_EXTENSIONS:
            return "WhatsApp Images"
        if suffix in VIDEO_EXTENSIONS:
            return "WhatsApp Videos"
        if suffix in AUDIO_EXTENSIONS:
            return "WhatsApp Audio"
        if suffix in DATABASE_EXTENSIONS:
            return "WhatsApp Databases"
        return "WhatsApp Documents"
    if "contact" in normalized_path:
        return "Contacts"
    if "device" in normalized_path or "device_information" in normalized_path:
        return "Device Information"
    if "download" in normalized_path:
        return "Downloads"
    if suffix in IMAGE_EXTENSIONS:
        return "Images"
    if suffix in VIDEO_EXTENSIONS:
        return "Videos"
    if suffix in AUDIO_EXTENSIONS:
        return "Audio"
    if suffix in DATABASE_EXTENSIONS:
        return "Databases"
    if suffix in APK_EXTENSIONS:
        return "Applications"
    if suffix in DOCUMENT_EXTENSIONS or suffix in TEXT_EXTENSIONS:
        return "Documents"
    return "Documents"


def detect_file_kind(file_name_or_path: str | Path) -> str:
    path_text = str(file_name_or_path).lower()
    suffix = Path(path_text).suffix.lower().lstrip(".")
    application_extensions = {"ipa", "exe", "dll", "so", "jar", "deb", "rpm", "dmg"} | APK_EXTENSIONS
    if suffix in IMAGE_EXTENSIONS:
        return "Image"
    if suffix in VIDEO_EXTENSIONS:
        return "Video"
    if suffix in AUDIO_EXTENSIONS:
        return "Audio"
    if suffix in DATABASE_EXTENSIONS:
        return "Database"
    if suffix in TEXT_EXTENSIONS:
        return "Text"
    if suffix in application_extensions:
        return "Application"
    return "Document"


def format_json_text(text: str) -> str:
    try:
        payload = json.loads(text)
        return json.dumps(payload, indent=2)
    except Exception:
        return text


def filter_evidence_records(records: List[Dict[str, Any]], query: str) -> List[Dict[str, Any]]:
    normalized_query = (query or "").strip().lower()
    if not normalized_query:
        return records

    return [
        record
        for record in records
        if normalized_query in (record.get("filename", "") or "").lower()
        or normalized_query in (record.get("path", "") or "").lower()
        or normalized_query in (record.get("sha256", "") or "").lower()
        or normalized_query in (record.get("md5", "") or "").lower()
        or normalized_query in (record.get("file_type", "") or "").lower()
        or normalized_query in (record.get("category", "") or "").lower()
    ]


class EvidenceViewer(QMainWindow):
    def __init__(self, case_number: Optional[str] = None, device_uid: Optional[str] = None):
        super().__init__()
        self.case_number = case_number
        self.device_uid = device_uid
        self.records: List[Dict[str, Any]] = []
        self.filtered_records: List[Dict[str, Any]] = []
        self.selected_category: Optional[str] = None
        self._refreshing_tree = False
        self._build_ui()
        self._load_data()

    def _build_ui(self) -> None:
        self.setWindowTitle("MFT-Pro Evidence Viewer")
        self.resize(1360, 860)

        central = QWidget(self)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(14)

        header = QLabel("Forensic Evidence Browser")
        header.setObjectName("page-title")
        layout.addWidget(header)

        stats_box = QGroupBox("Statistics")
        stats_box.setObjectName("card")
        stats_layout = QHBoxLayout(stats_box)
        self.total_files_label = QLabel("Total Files: 0")
        self.category_count_labels = {
            category: QLabel(f"{category}: 0")
            for category in EVIDENCE_CATEGORIES
        }
        stats_layout.addWidget(self.total_files_label)
        for label in self.category_count_labels.values():
            stats_layout.addWidget(label)
        stats_layout.addStretch()
        layout.addWidget(stats_box)

        splitter = QSplitter(Qt.Horizontal, self)

        left_panel = QFrame(self)
        left_panel.setObjectName("card")
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(16, 16, 16, 16)
        left_layout.setSpacing(8)
        category_title = QLabel("Categories")
        category_title.setObjectName("section-title")
        left_layout.addWidget(category_title)
        self.tree = QTreeWidget(self)
        self.tree.setHeaderHidden(True)
        self.tree.itemSelectionChanged.connect(self._on_tree_selection_changed)
        left_layout.addWidget(self.tree)
        splitter.addWidget(left_panel)

        center_panel = QFrame(self)
        center_panel.setObjectName("card")
        center_layout = QVBoxLayout(center_panel)
        center_layout.setContentsMargins(16, 16, 16, 16)
        center_layout.setSpacing(10)

        search_layout = QHBoxLayout()
        self.search_box = QLineEdit(self)
        self.search_box.setPlaceholderText("Search filename, path, extension, or hash")
        self.search_box.textChanged.connect(self._apply_filter)
        search_layout.addWidget(self.search_box)

        self.category_filter_box = QComboBox(self)
        self.category_filter_box.addItem("All Categories")
        self.category_filter_box.addItems(EVIDENCE_CATEGORIES)
        self.category_filter_box.currentTextChanged.connect(self._apply_filter)
        search_layout.addWidget(QLabel("Category"))
        search_layout.addWidget(self.category_filter_box)

        self.date_filter_box = QComboBox(self)
        self.date_filter_box.addItem("All Dates")
        self.date_filter_box.addItems(["Today", "Last 7 Days", "Last 30 Days"])
        self.date_filter_box.currentTextChanged.connect(self._apply_filter)
        search_layout.addWidget(QLabel("Date"))
        search_layout.addWidget(self.date_filter_box)

        self.extension_filter_box = QComboBox(self)
        self.extension_filter_box.addItem("All Extensions")
        self.extension_filter_box.addItems(["jpg", "png", "pdf", "db", "apk", "txt"])
        self.extension_filter_box.currentTextChanged.connect(self._apply_filter)
        search_layout.addWidget(QLabel("Extension"))
        search_layout.addWidget(self.extension_filter_box)

        self.hash_filter_box = QLineEdit(self)
        self.hash_filter_box.setPlaceholderText("Hash")
        self.hash_filter_box.textChanged.connect(self._apply_filter)
        search_layout.addWidget(self.hash_filter_box)

        search_layout.addWidget(QLabel("Sort"))
        self.sort_box = QComboBox(self)
        self.sort_box.addItems(["Name", "Size", "Date", "Type"])
        self.sort_box.currentTextChanged.connect(self._apply_filter)
        search_layout.addWidget(self.sort_box)

        self.sort_order_box = QComboBox(self)
        self.sort_order_box.addItems(["Ascending", "Descending"])
        self.sort_order_box.currentTextChanged.connect(self._apply_filter)
        search_layout.addWidget(self.sort_order_box)
        center_layout.addLayout(search_layout)

        self.table = QTableWidget(self)
        self.table.setColumnCount(7)
        self.table.setHorizontalHeaderLabels(["Filename", "Category", "Size", "Created", "Modified", "SHA256", "Source"])
        self.table.setAlternatingRowColors(True)
        self.table.setIconSize(QSize(64, 64))
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setSortingEnabled(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._show_selected_preview)
        center_layout.addWidget(self.table, stretch=1)
        splitter.addWidget(center_panel)

        preview_panel = QFrame(self)
        preview_panel.setObjectName("card")
        preview_layout = QVBoxLayout(preview_panel)
        preview_layout.setContentsMargins(16, 16, 16, 16)
        preview_layout.setSpacing(10)

        metadata_box = QGroupBox("Metadata")
        metadata_layout = QVBoxLayout(metadata_box)
        self.metadata_filename = QLabel("Filename: -")
        self.metadata_path = QLabel("Path: -")
        self.metadata_size = QLabel("Size: -")
        self.metadata_sha256 = QLabel("SHA256: -")
        self.metadata_md5 = QLabel("MD5: -")
        self.metadata_created = QLabel("Created: -")
        self.metadata_modified = QLabel("Modified: -")
        for label in [
            self.metadata_filename,
            self.metadata_path,
            self.metadata_size,
            self.metadata_sha256,
            self.metadata_md5,
            self.metadata_created,
            self.metadata_modified,
        ]:
            label.setWordWrap(True)
            metadata_layout.addWidget(label)
        preview_layout.addWidget(metadata_box)

        preview_box = QGroupBox("Content Preview")
        preview_layout = QVBoxLayout(preview_box)
        self.preview_status = QLabel("Select an evidence item to inspect.")
        self.preview_status.setWordWrap(True)
        self.preview_image_label = QLabel()
        self.preview_image_label.setAlignment(Qt.AlignCenter)
        self.preview_image_label.setMinimumSize(240, 180)
        self.preview_image_label.setObjectName("preview-surface")
        self.preview_text_edit = QTextEdit(self)
        self.preview_text_edit.setReadOnly(True)
        self.preview_text_edit.setPlaceholderText("Preview will appear here")
        self.sqlite_table = QTableWidget(self)
        self.sqlite_table.setAlternatingRowColors(True)
        self.sqlite_table.setVisible(False)
        self.image_scroll = QScrollArea(self)
        self.image_scroll.setWidget(self.preview_image_label)
        self.image_scroll.setWidgetResizable(True)
        self.image_scroll.setVisible(False)
        self.preview_text_edit.setVisible(False)
        preview_layout.addWidget(self.preview_status)
        preview_layout.addWidget(self.image_scroll)
        preview_layout.addWidget(self.preview_text_edit)
        preview_layout.addWidget(self.sqlite_table)
        preview_layout.addStretch()
        preview_panel.layout().addWidget(preview_box)

        splitter.addWidget(preview_panel)
        splitter.setSizes([240, 760, 360])
        layout.addWidget(splitter, stretch=1)

    def _cases_root(self) -> Path:
        return Path(__file__).resolve().parent.parent / "cases"

    def _case_root(self) -> Optional[Path]:
        if not self.case_number:
            return None
        return self._cases_root() / self.case_number

    def _device_roots(self) -> List[Path]:
        case_root = self._case_root()
        if not case_root:
            return []

        devices_root = case_root / "devices"
        if not devices_root.exists():
            return []

        if self.device_uid:
            device_root = devices_root / self.device_uid
            return [device_root] if device_root.exists() else []

        return sorted(path for path in devices_root.iterdir() if path.is_dir())

    def _path_key(self, path_value: str | Path) -> str:
        path = Path(path_value)
        try:
            return str(path.resolve()).lower()
        except Exception:
            return str(path).lower()

    def _database_records_by_path(self) -> Dict[str, Dict[str, Any]]:
        if self.case_number and self.device_uid:
            records = get_evidence_by_device(self.case_number, self.device_uid)
        elif self.case_number:
            records = get_evidence_by_case(self.case_number)
        else:
            records = []
        return {self._path_key(record.get("path", "")): record for record in records}

    def _load_index_records(self) -> List[Dict[str, Any]]:
        records: List[Dict[str, Any]] = []
        for device_root in self._device_roots():
            index_path = device_root / "evidence_index.json"
            if not index_path.exists():
                continue
            try:
                payload = json.loads(index_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(payload, list):
                continue
            for entry in payload:
                if not isinstance(entry, dict):
                    continue
                resolved_path = device_root / entry.get("path", "")
                records.append(
                    {
                        "case_number": self.case_number or "",
                        "device_uid": device_root.name,
                        "filename": Path(entry.get("path", "")).name,
                        "path": str(resolved_path),
                        "size": entry.get("size", 0),
                        "sha256": entry.get("hash", ""),
                        "md5": "",
                        "created_time": entry.get("created", ""),
                        "modified_time": entry.get("modified", ""),
                        "acquired_time": "",
                        "file_type": Path(entry.get("path", "")).suffix.lower().lstrip(".") or "file",
                        "category": entry.get("category") or classify_evidence_category(str(resolved_path), Path(entry.get("path", "")).suffix),
                        "source": entry.get("source", ""),
                    }
                )
        return records

    def _load_data(self) -> None:
        self.records = self._load_index_records()
        if not self.records:
            self.records = list(self._database_records_by_path().values())

        self._apply_filter()
        self._clear_preview()

    def _refresh_tree(self) -> None:
        self._refreshing_tree = True
        self.tree.clear()
        if not self.case_number:
            self._refreshing_tree = False
            return

        case_item = QTreeWidgetItem([self.case_number])
        case_item.setExpanded(True)
        self.tree.addTopLevelItem(case_item)

        device_name = self.device_uid or "All Devices"
        device_item = QTreeWidgetItem([device_name])
        case_item.addChild(device_item)
        device_item.setExpanded(True)

        counts = self._category_counts(self.records)
        all_item = QTreeWidgetItem([f"All Evidence ({len(self.records)})"])
        all_item.setData(0, Qt.UserRole, None)
        device_item.addChild(all_item)

        for category_name in EVIDENCE_CATEGORIES:
            category_item = QTreeWidgetItem([f"{category_name} ({counts.get(category_name, 0)})"])
            category_item.setData(0, Qt.UserRole, category_name)
            device_item.addChild(category_item)

        self.tree.expandAll()
        self._refreshing_tree = False

    def _refresh_table(self) -> None:
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.filtered_records))
        for row_index, record in enumerate(self.filtered_records):
            filename_item = QTableWidgetItem(str(record.get("filename", "")))
            filename_item.setData(Qt.UserRole, record)
            file_path = Path(record.get("path", ""))
            category = record.get("category") or classify_evidence_category(record.get("path", ""), record.get("file_type", ""))
            if category == "Images" and file_path.exists():
                pixmap = QPixmap(str(file_path))
                if not pixmap.isNull():
                    filename_item.setIcon(QIcon(pixmap.scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
                    self.table.setRowHeight(row_index, 72)

            self.table.setItem(row_index, 0, filename_item)
            self.table.setItem(row_index, 1, QTableWidgetItem(category))
            self.table.setItem(row_index, 2, QTableWidgetItem(self._format_size(int(record.get("size", 0)))))
            self.table.setItem(row_index, 3, QTableWidgetItem(str(record.get("created_time", ""))))
            self.table.setItem(row_index, 4, QTableWidgetItem(str(record.get("modified_time", ""))))
            self.table.setItem(row_index, 5, QTableWidgetItem(str(record.get("sha256", ""))))
            self.table.setItem(row_index, 6, QTableWidgetItem(str(record.get("source", ""))))
        self.table.setSortingEnabled(True)

    def _refresh_stats(self) -> None:
        total_files = len(self.filtered_records)
        self.total_files_label.setText(f"Total Files: {total_files}")
        counts = self._category_counts(self.filtered_records)
        for category, label in self.category_count_labels.items():
            label.setText(f"{category}: {counts.get(category, 0)}")

    def _category_counts(self, records: List[Dict[str, Any]]) -> Dict[str, int]:
        counts = {category: 0 for category in EVIDENCE_CATEGORIES}
        for record in records:
            category = record.get("category") or classify_evidence_category(record.get("path", ""), record.get("file_type", ""))
            if category in counts:
                counts[category] += 1
        return counts

    def _sort_records(self, records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        sort_key = self.sort_box.currentText() if hasattr(self, "sort_box") else "Name"
        reverse = self.sort_order_box.currentText() == "Descending" if hasattr(self, "sort_order_box") else False

        if sort_key == "Size":
            key_func = lambda record: int(record.get("size", 0))
        elif sort_key == "Date":
            key_func = lambda record: str(record.get("modified_time", ""))
        elif sort_key == "Type":
            key_func = lambda record: (
                str(record.get("category") or classify_evidence_category(record.get("path", ""), record.get("file_type", ""))),
                str(record.get("filename", "")).lower(),
            )
        else:
            key_func = lambda record: str(record.get("filename", "")).lower()

        return sorted(records, key=key_func, reverse=reverse)

    def _matches_date_filter(self, record: Dict[str, Any]) -> bool:
        selected = self.date_filter_box.currentText() if hasattr(self, "date_filter_box") else "All Dates"
        if selected == "All Dates":
            return True

        from datetime import datetime, timedelta

        def parse_timestamp(value: Any) -> Optional[datetime]:
            if not value:
                return None
            if isinstance(value, datetime):
                return value
            text = str(value)
            if "T" in text:
                try:
                    return datetime.fromisoformat(text)
                except ValueError:
                    pass
            try:
                return datetime.fromtimestamp(float(text))
            except (TypeError, ValueError):
                return None

        timestamp = parse_timestamp(record.get("modified_time") or record.get("created_time"))
        if timestamp is None:
            return False
        now = datetime.now()
        if selected == "Today":
            return timestamp.date() == now.date()
        if selected == "Last 7 Days":
            return timestamp >= now - timedelta(days=7)
        if selected == "Last 30 Days":
            return timestamp >= now - timedelta(days=30)
        return True

    def _apply_filter(self, query: Optional[str] = None) -> None:
        query_text = self.search_box.text() if hasattr(self, "search_box") else (query or "")
        records = filter_evidence_records(self.records, query_text)
        selected_category = self.category_filter_box.currentText() if hasattr(self, "category_filter_box") else None
        if selected_category and selected_category != "All Categories":
            records = [record for record in records if (record.get("category") or classify_evidence_category(record.get("path", ""), record.get("file_type", ""))) == selected_category]
        if self.selected_category:
            records = [
                record
                for record in records
                if (record.get("category") or classify_evidence_category(record.get("path", ""), record.get("file_type", ""))) == self.selected_category
            ]
        extension_filter = self.extension_filter_box.currentText() if hasattr(self, "extension_filter_box") else "All Extensions"
        if extension_filter and extension_filter != "All Extensions":
            records = [record for record in records if str(record.get("file_type", "")).lower() == extension_filter.lower()]
        if hasattr(self, "date_filter_box"):
            records = [record for record in records if self._matches_date_filter(record)]
        hash_filter = self.hash_filter_box.text().strip() if hasattr(self, "hash_filter_box") else ""
        if hash_filter:
            records = [record for record in records if hash_filter.lower() in str(record.get("sha256", "")).lower()]
        self.filtered_records = self._sort_records(records)
        self._refresh_tree()
        self._refresh_table()
        self._refresh_stats()

    def _on_tree_selection_changed(self) -> None:
        if self._refreshing_tree:
            return
        selected_item = self.tree.currentItem()
        if not selected_item:
            return
        category = selected_item.data(0, Qt.UserRole)
        self.selected_category = category
        self._apply_filter()

    def _clear_preview(self) -> None:
        self.preview_status.setText("Select an evidence item to inspect.")
        self.image_scroll.setVisible(False)
        self.preview_text_edit.setVisible(False)
        self.sqlite_table.setVisible(False)
        self.sqlite_table.setRowCount(0)
        self.sqlite_table.setColumnCount(0)
        self.preview_image_label.clear()
        self.preview_text_edit.setPlainText("")
        self.metadata_filename.setText("Filename: -")
        self.metadata_path.setText("Path: -")
        self.metadata_size.setText("Size: -")
        self.metadata_sha256.setText("SHA256: -")
        self.metadata_md5.setText("MD5: -")
        self.metadata_created.setText("Created: -")
        self.metadata_modified.setText("Modified: -")

    def _show_selected_preview(self) -> None:
        selected_rows = self.table.selectionModel().selectedRows()
        if not selected_rows:
            self._clear_preview()
            return

        row_index = selected_rows[0].row()
        filename_item = self.table.item(row_index, 0)
        if not filename_item:
            return
        record = filename_item.data(Qt.UserRole)
        if not record:
            return
        self.metadata_filename.setText(f"Filename: {record.get('filename', '-')}")
        self.metadata_path.setText(f"Path: {record.get('path', '-')}")
        self.metadata_size.setText(f"Size: {record.get('size', 0)}")
        self.metadata_sha256.setText(f"SHA256: {record.get('sha256', '-')}")
        self.metadata_md5.setText(f"MD5: {record.get('md5', '-')}")
        self.metadata_created.setText(f"Created: {record.get('created_time', '-')}")
        self.metadata_modified.setText(f"Modified: {record.get('modified_time', '-')}")

        file_path = Path(record.get("path", ""))
        kind = detect_file_kind(file_path)
        self.preview_status.setText(f"Preview type: {kind}")

        if kind == "Image" and file_path.exists():
            pixmap = QPixmap(str(file_path))
            if not pixmap.isNull():
                self.preview_image_label.setPixmap(pixmap.scaled(640, 480, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                self.image_scroll.setVisible(True)
                self.preview_text_edit.setVisible(False)
                self.sqlite_table.setVisible(False)
                return

        if kind in {"Text", "Document"} and file_path.exists():
            try:
                text = file_path.read_text(encoding="utf-8", errors="ignore")
                if kind == "Text" and file_path.suffix.lower() == ".json":
                    text = format_json_text(text)
                self.preview_text_edit.setPlainText(text[:20000])
                self.preview_text_edit.setVisible(True)
                self.image_scroll.setVisible(False)
                self.sqlite_table.setVisible(False)
                return
            except Exception:
                self.preview_text_edit.setPlainText("Unable to read file contents.")
                self.preview_text_edit.setVisible(True)
                self.image_scroll.setVisible(False)
                self.sqlite_table.setVisible(False)
                return

        if kind == "Database" and file_path.exists():
            self._show_sqlite_database(file_path)
            return

        self.preview_text_edit.setPlainText("No preview available for this evidence item.")
        self.preview_text_edit.setVisible(True)
        self.image_scroll.setVisible(False)
        self.sqlite_table.setVisible(False)

    def _quote_identifier(self, value: str) -> str:
        return '"' + value.replace('"', '""') + '"'

    def _show_sqlite_database(self, path: Path) -> None:
        preview_text = self._preview_sqlite_database(path)
        self.preview_text_edit.setPlainText(preview_text)
        self.preview_text_edit.setVisible(True)
        self.image_scroll.setVisible(False)

        self.sqlite_table.setRowCount(0)
        self.sqlite_table.setColumnCount(0)
        try:
            with sqlite3.connect(path) as conn:
                tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
                if not tables:
                    self.sqlite_table.setVisible(False)
                    return

                table_name = tables[0][0]
                quoted_table = self._quote_identifier(table_name)
                columns = [row[1] for row in conn.execute(f"PRAGMA table_info({quoted_table})").fetchall()]
                preview_rows = conn.execute(f"SELECT * FROM {quoted_table} LIMIT 50").fetchall()

                self.sqlite_table.setColumnCount(len(columns))
                self.sqlite_table.setHorizontalHeaderLabels(columns)
                self.sqlite_table.setRowCount(len(preview_rows))
                for row_index, row in enumerate(preview_rows):
                    for column_index, value in enumerate(row):
                        self.sqlite_table.setItem(row_index, column_index, QTableWidgetItem(str(value)))
                self.sqlite_table.resizeColumnsToContents()
                self.sqlite_table.setVisible(True)
        except Exception:
            self.sqlite_table.setVisible(False)

    def _preview_sqlite_database(self, path: Path) -> str:
        try:
            with sqlite3.connect(path) as conn:
                tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
                if not tables:
                    return "No tables found in the database."

                lines = [f"Database: {path.name}", f"Tables: {len(tables)}", ""]
                for (table_name,) in tables:
                    quoted_table = self._quote_identifier(table_name)
                    row_count = conn.execute(f"SELECT COUNT(*) FROM {quoted_table}").fetchone()[0]
                    preview_rows = conn.execute(f"SELECT * FROM {quoted_table} LIMIT 3").fetchall()
                    lines.append(f"Table: {table_name}")
                    lines.append(f"Row Count: {row_count}")
                    if preview_rows:
                        lines.append("Preview:")
                        for row in preview_rows:
                            lines.append(str(row))
                    else:
                        lines.append("Preview: <empty>")
                    lines.append("")
                return "\n".join(lines)
        except Exception as exc:
            return f"Unable to inspect SQLite database: {exc}"

    def _format_size(self, size_bytes: int) -> str:
        units = ["B", "KB", "MB", "GB", "TB"]
        size = float(size_bytes)
        for unit in units:
            if size < 1024 or unit == units[-1]:
                return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} {unit}"
            size /= 1024
        return f"{size:.1f} TB"

    def _format_timestamp(self, timestamp: float) -> str:
        from datetime import datetime

        return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M:%S")


def main() -> None:
    app = QApplication(sys.argv)
    window = EvidenceViewer(case_number="CASE-1", device_uid="DEVICE-1")
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
