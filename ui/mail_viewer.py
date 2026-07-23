"""Forensic mail viewer — Outlook/Thunderbird-style three-panel layout."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.mail.engine import MailInvestigationEngine
from core.mail.header_analysis import build_header_analysis_html
from core.mail.preview import build_message_reading_html, sanitize_html_body


class MailViewer(QWidget):
    """Professional mail evidence viewer with folders, threads, and forensic headers."""

    import_more_requested = Signal()
    PAGE_SIZE = 150
    STANDARD_FOLDERS = ("Inbox", "Sent", "Drafts", "Trash", "Spam", "Archive")

    def __init__(
        self,
        case_number: str,
        *,
        device_uid: str = "mail_import",
        import_key: Optional[str] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.case_number = case_number
        self.device_uid = device_uid
        self.engine = MailInvestigationEngine(case_number, device_uid=device_uid)
        self._current_import_key: Optional[str] = import_key
        self._selected_message_id: Optional[int] = None
        self._rows: List[Dict] = []
        self._total = 0
        self._offset = 0
        self._current_folder = "All"
        self._conversation_mode = False
        self._build_ui()
        self._maybe_repair_folders()
        self.refresh_all()

    def _maybe_repair_folders(self) -> None:
        if not self.engine.headers_need_repair():
            return
        self.engine.refolder_indexed_messages()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        toolbar = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search sender, receiver, subject, keyword, domain, Message-ID…")
        self.search_input.returnPressed.connect(self._run_search)
        self.has_attachment_filter = QCheckBox("Has attachment")
        self.unread_filter = QCheckBox("Unread")
        search_btn = QPushButton("Search")
        search_btn.setObjectName("primary-btn")
        search_btn.clicked.connect(self._run_search)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh_all)
        export_btn = QPushButton("Export")
        export_btn.setObjectName("action-btn")
        export_btn.clicked.connect(self._export_menu)
        import_more_btn = QPushButton("Import More")
        import_more_btn.clicked.connect(self._request_import_more)
        self.count_label = QLabel("")
        self.count_label.setObjectName("muted")
        toolbar.addWidget(self.search_input, stretch=1)
        toolbar.addWidget(self.has_attachment_filter)
        toolbar.addWidget(self.unread_filter)
        toolbar.addWidget(search_btn)
        toolbar.addWidget(refresh_btn)
        toolbar.addWidget(export_btn)
        toolbar.addWidget(import_more_btn)
        toolbar.addWidget(self.count_label)
        root.addLayout(toolbar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        left = QFrame()
        left.setObjectName("artifact-sidebar")
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(8, 8, 8, 8)
        left_layout.addWidget(QLabel("Folders"))
        self.mailbox_tree = QTreeWidget()
        self.mailbox_tree.setHeaderHidden(True)
        self.mailbox_tree.itemClicked.connect(self._on_folder_clicked)
        left_layout.addWidget(self.mailbox_tree)
        splitter.addWidget(left)

        center = QFrame()
        center_layout = QVBoxLayout(center)
        center_layout.setContentsMargins(0, 0, 0, 0)
        self.message_table = QTableWidget(0, 10)
        self.message_table.setHorizontalHeaderLabels(
            ["From", "To", "Subject", "Date", "Att", "Flag", "Priority", "Read", "Size", "Folder"]
        )
        self.message_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.message_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.message_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.message_table.itemSelectionChanged.connect(self._on_message_selected)
        center_layout.addWidget(self.message_table)
        pager = QHBoxLayout()
        self.prev_btn = QPushButton("Previous")
        self.prev_btn.clicked.connect(self._prev_page)
        self.next_btn = QPushButton("Next")
        self.next_btn.clicked.connect(self._next_page)
        self.page_label = QLabel("")
        self.page_label.setObjectName("muted")
        pager.addWidget(self.prev_btn)
        pager.addWidget(self.next_btn)
        pager.addStretch()
        pager.addWidget(self.page_label)
        center_layout.addLayout(pager)
        splitter.addWidget(center)

        right = QFrame()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        self.thread_view = QTextBrowser()
        self.thread_view.setOpenExternalLinks(False)
        self.preview_tabs = QTabWidget()
        self.message_view = QTextBrowser()
        self.message_view.setOpenExternalLinks(False)
        self.headers_view = QTextBrowser()
        self.header_analysis_view = QTextBrowser()
        self.body_plain_view = QTextBrowser()
        self.body_html_view = QTextBrowser()
        self.raw_view = QTextBrowser()
        self.attachments_table = QTableWidget(0, 5)
        self.attachments_table.setHorizontalHeaderLabels(["File", "Type", "Size", "SHA256", "MD5"])
        self.attachments_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.attachments_table.itemDoubleClicked.connect(self._open_attachment)
        self.preview_tabs.addTab(self.message_view, "Message")
        self.preview_tabs.addTab(self.thread_view, "Thread")
        self.preview_tabs.addTab(self.body_html_view, "HTML")
        self.preview_tabs.addTab(self.body_plain_view, "Plain Text")
        self.preview_tabs.addTab(self.attachments_table, "Attachments")
        self.preview_tabs.addTab(self.header_analysis_view, "Header Analysis")
        self.preview_tabs.addTab(self.headers_view, "Raw Headers")
        self.preview_tabs.addTab(self.raw_view, "Raw Source")
        right_layout.addWidget(self.preview_tabs)
        attachment_actions = QHBoxLayout()
        open_btn = QPushButton("Open Attachment")
        open_btn.clicked.connect(self._open_selected_attachment)
        export_btn = QPushButton("Export Attachment")
        export_btn.clicked.connect(self._export_selected_attachment)
        attachment_actions.addWidget(open_btn)
        attachment_actions.addWidget(export_btn)
        attachment_actions.addStretch()
        right_layout.addLayout(attachment_actions)
        splitter.addWidget(right)

        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        splitter.setStretchFactor(2, 3)
        root.addWidget(splitter, stretch=1)

    def refresh_all(self) -> None:
        self._populate_folders()
        self._run_search()

    def _populate_folders(self) -> None:
        self.mailbox_tree.clear()
        total = self.engine.message_count()
        scope_key = self._current_import_key
        counts = self.engine.folder_counts(import_key=scope_key)
        scope_total = self.engine.message_count(import_key=scope_key) if scope_key else total

        all_item = QTreeWidgetItem([f"All Mail ({total:,})"])
        all_item.setData(0, Qt.ItemDataRole.UserRole, "All")
        self.mailbox_tree.addTopLevelItem(all_item)

        sources_root = QTreeWidgetItem(["Imported Sources"])
        sources_root.setData(0, Qt.ItemDataRole.UserRole, None)
        sources = self.engine.list_import_sources()
        for source in sources:
            key = str(source.get("import_key") or "legacy")
            label = str(source.get("display_name") or key)
            count = int(source.get("message_count") or 0)
            source_item = QTreeWidgetItem([f"{label} ({count:,})"])
            source_item.setData(0, Qt.ItemDataRole.UserRole, "source")
            source_item.setData(0, Qt.ItemDataRole.UserRole + 1, key)
            source_counts = self.engine.folder_counts(import_key=key)
            for folder in self.STANDARD_FOLDERS:
                folder_count = source_counts.get(folder, 0)
                if folder_count <= 0:
                    continue
                child = QTreeWidgetItem([f"{folder} ({folder_count:,})"])
                child.setData(0, Qt.ItemDataRole.UserRole, folder)
                child.setData(0, Qt.ItemDataRole.UserRole + 1, key)
                source_item.addChild(child)
            sources_root.addChild(source_item)
            if scope_key and key == scope_key:
                source_item.setSelected(True)
                self.mailbox_tree.setCurrentItem(source_item)
        self.mailbox_tree.addTopLevelItem(sources_root)
        sources_root.setExpanded(True)

        if scope_key:
            title = next((s.get("display_name") for s in sources if s.get("import_key") == scope_key), scope_key)
            scoped = QTreeWidgetItem([f"Current: {title} ({scope_total:,})"])
            scoped.setData(0, Qt.ItemDataRole.UserRole, "All")
            scoped.setData(0, Qt.ItemDataRole.UserRole + 1, scope_key)
            self.mailbox_tree.insertTopLevelItem(1, scoped)

        folders_root = QTreeWidgetItem(["Standard Folders"])
        folders_root.setData(0, Qt.ItemDataRole.UserRole, None)
        for folder in self.STANDARD_FOLDERS:
            count = counts.get(folder, 0)
            if scope_key and count <= 0:
                continue
            item = QTreeWidgetItem([f"{folder} ({count:,})"])
            item.setData(0, Qt.ItemDataRole.UserRole, folder)
            if scope_key:
                item.setData(0, Qt.ItemDataRole.UserRole + 1, scope_key)
            folders_root.addChild(item)
        self.mailbox_tree.addTopLevelItem(folders_root)
        folders_root.setExpanded(True)

        conv_result = self.engine.list_conversations(import_key=scope_key, limit=1, offset=0)
        conv_count = int(conv_result.get("total") or 0)
        conv_item = QTreeWidgetItem([f"Conversations ({conv_count:,})"])
        conv_item.setData(0, Qt.ItemDataRole.UserRole, "Conversations")
        if scope_key:
            conv_item.setData(0, Qt.ItemDataRole.UserRole + 1, scope_key)
        self.mailbox_tree.addTopLevelItem(conv_item)

        search_item = QTreeWidgetItem(["Search Results"])
        search_item.setData(0, Qt.ItemDataRole.UserRole, "Search Results")
        self.mailbox_tree.addTopLevelItem(search_item)

    def _on_folder_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        kind = item.data(0, Qt.ItemDataRole.UserRole)
        if kind is None:
            return
        import_key = item.data(0, Qt.ItemDataRole.UserRole + 1)
        if kind == "source":
            self._current_import_key = str(import_key) if import_key else None
            self._current_folder = "All"
        elif kind == "All":
            self._current_folder = "All"
            if import_key:
                self._current_import_key = str(import_key)
            else:
                self._current_import_key = None
        else:
            self._current_folder = str(kind)
            if import_key:
                self._current_import_key = str(import_key)
        self._conversation_mode = self._current_folder == "Conversations"
        self._offset = 0
        self._run_search()

    def _parse_search_query(self, text: str) -> Dict[str, Optional[str]]:
        tokens = text.strip()
        params: Dict[str, Optional[str]] = {"query": tokens or None}
        if not tokens:
            return params
        lowered = tokens.lower()
        for key in ("from:", "sender:", "to:", "domain:", "subject:", "attachment:", "message-id:"):
            if lowered.startswith(key):
                value = tokens[len(key) :].strip()
                field = key.rstrip(":")
                if field in {"from", "sender"}:
                    params = {"sender": value}
                elif field == "to":
                    params = {"recipient": value}
                elif field == "domain":
                    params = {"domain": value}
                elif field == "subject":
                    params = {"query": value}
                elif field == "attachment":
                    params = {"attachment_name": value}
                elif field == "message-id":
                    params = {"message_id": value}
                return params
        return params

    def _run_search(self) -> None:
        search_params = self._parse_search_query(self.search_input.text())
        folder = None if self._current_folder in {"All", "Search Results", "Conversations"} else self._current_folder
        if self._conversation_mode:
            result = self.engine.list_conversations(
                folder=folder,
                import_key=self._current_import_key,
                limit=self.PAGE_SIZE,
                offset=self._offset,
            )
            self._rows = []
            for row in result.get("rows") or []:
                self._rows.append(
                    {
                        "message_id": row.get("thread_key"),
                        "subject": row.get("subject"),
                        "sender": row.get("sender"),
                        "recipients_to": f"{row.get('message_count', 1)} message(s)",
                        "date_utc": row.get("date_utc"),
                        "has_attachments": row.get("has_attachments"),
                        "size_bytes": 0,
                        "read_flag": 0 if row.get("unread_count") else 1,
                        "thread_key": row.get("thread_key"),
                        "folder": "Conversations",
                        "flagged": 0,
                        "priority": 0,
                        "_conversation": True,
                    }
                )
            self._total = int(result.get("total") or 0)
        else:
            result = self.engine.search(
                folder=folder if self._current_folder != "All" else "All",
                import_key=self._current_import_key,
                query=search_params.get("query"),
                sender=search_params.get("sender"),
                recipient=search_params.get("recipient"),
                domain=search_params.get("domain"),
                message_id=search_params.get("message_id"),
                attachment_name=search_params.get("attachment_name"),
                has_attachment=True if self.has_attachment_filter.isChecked() else None,
                unread_only=True if self.unread_filter.isChecked() else None,
                limit=self.PAGE_SIZE,
                offset=self._offset,
            )
            self._rows = list(result.get("rows") or [])
            self._total = int(result.get("total") or 0)

        self.message_table.setRowCount(len(self._rows))
        for row_index, row in enumerate(self._rows):
            size_kb = int(row.get("size_bytes") or 0) // 1024
            read_label = "Unread" if not row.get("read_flag") else "Read"
            priority = int(row.get("priority") or 0)
            values = [
                row.get("sender") or "",
                row.get("recipients_to") or "",
                row.get("subject") or "(No Subject)",
                row.get("date_utc") or "",
                "📎" if row.get("has_attachments") else "",
                "🚩" if row.get("flagged") else "",
                str(priority) if priority else "",
                read_label,
                f"{size_kb} KB" if size_kb else "",
                row.get("folder") or "",
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setData(Qt.ItemDataRole.UserRole, row.get("message_id"))
                item.setData(Qt.ItemDataRole.UserRole + 1, row.get("thread_key"))
                item.setData(Qt.ItemDataRole.UserRole + 2, row.get("_conversation"))
                self.message_table.setItem(row_index, col, item)
        page = self._offset // self.PAGE_SIZE + 1
        pages = max(1, (self._total + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        mode = "conversations" if self._conversation_mode else "messages"
        self.page_label.setText(f"Page {page} of {pages} — {self._total:,} {mode}")
        self.count_label.setText(f"{self.engine.message_count(import_key=self._current_import_key):,} in view")
        self.prev_btn.setEnabled(self._offset > 0)
        self.next_btn.setEnabled(self._offset + self.PAGE_SIZE < self._total)

    def _prev_page(self) -> None:
        self._offset = max(0, self._offset - self.PAGE_SIZE)
        self._run_search()

    def _next_page(self) -> None:
        if self._offset + self.PAGE_SIZE < self._total:
            self._offset += self.PAGE_SIZE
            self._run_search()

    def _load_raw_source(self, payload: Dict) -> str:
        import json

        from core.mail.mbox_extractor import read_mbox_message_bytes

        metadata = payload.get("metadata_json") or {}
        if isinstance(metadata, str):
            try:
                metadata = json.loads(metadata)
            except json.JSONDecodeError:
                metadata = {}
        mbox_path = metadata.get("mbox_path")
        mbox_index = metadata.get("mbox_index")
        if mbox_path is not None and mbox_index is not None:
            data = read_mbox_message_bytes(Path(str(mbox_path)), int(mbox_index))
            if data:
                return data.decode("utf-8", errors="replace")

        source_path = payload.get("source_path")
        if source_path:
            path = Path(str(source_path))
            if path.is_file() and path.suffix.lower() == ".eml":
                try:
                    return path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    pass
        headers = payload.get("headers_raw") or ""
        body = payload.get("body_plain") or payload.get("body_html") or ""
        return f"{headers}\n\n{body}".strip()

    def _build_thread_html(self, thread_key: str) -> str:
        messages = self.engine.get_thread_messages(thread_key)
        if not messages:
            return "<p>No thread messages found.</p>"
        blocks = []
        for index, message in enumerate(messages):
            sender = message.get("sender") or "Unknown"
            subject = message.get("subject") or "(No Subject)"
            date = message.get("date_utc") or ""
            body = message.get("body_plain") or message.get("body_html") or ""
            blocks.append(
                f"<div style='margin-bottom:14px;padding-bottom:10px;border-bottom:1px solid #d8dee8;'>"
                f"<div style='font-weight:600;color:#0b1f33;'>{index + 1}. {sender}</div>"
                f"<div style='color:#5c6b7a;font-size:12px;'>{date} — {subject}</div>"
                f"<div style='margin-top:8px;white-space:pre-wrap;'>{body[:4000]}</div>"
                f"</div>"
            )
        return (
            "<html><body style='font-family:Segoe UI,Arial,sans-serif;font-size:13px;padding:12px;'>"
            + "".join(blocks)
            + "</body></html>"
        )

    def _on_message_selected(self) -> None:
        selected = self.message_table.selectionModel().selectedRows()
        if not selected:
            return
        item = self.message_table.item(selected[0].row(), 0)
        if item is None:
            return
        is_conversation = bool(item.data(Qt.ItemDataRole.UserRole + 2))
        thread_key = item.data(Qt.ItemDataRole.UserRole + 1)
        message_id = item.data(Qt.ItemDataRole.UserRole)
        payload = None
        if is_conversation and thread_key:
            thread_messages = self.engine.get_thread_messages(str(thread_key))
            if thread_messages:
                payload = self.engine.get_message(int(thread_messages[-1]["message_id"]))
        elif message_id is not None:
            payload = self.engine.get_message(int(message_id))
            self._selected_message_id = int(message_id)
        if not payload:
            return

        staging = self.engine.import_root / "attachments_cache"
        attachments = self.engine.ensure_message_attachments(payload, staging)
        payload = dict(payload)
        payload["attachments"] = attachments

        preview_payload = dict(payload)
        preview_payload["body_html"] = sanitize_html_body(payload.get("body_html") or "")
        self.message_view.setHtml(build_message_reading_html(preview_payload))
        self.header_analysis_view.setHtml(build_header_analysis_html(payload.get("headers_raw") or ""))
        self.headers_view.setPlainText(payload.get("headers_raw") or "")
        self.body_plain_view.setPlainText(payload.get("body_plain") or "(No plain-text body)")
        html = sanitize_html_body(payload.get("body_html") or "")
        if html:
            self.body_html_view.setHtml(html)
        else:
            self.body_html_view.setPlainText("(No HTML body)")
        self.raw_view.setPlainText(self._load_raw_source(payload))
        self.thread_view.setHtml(self._build_thread_html(str(payload.get("thread_key") or thread_key or "")))

        attachments = payload.get("attachments") or []
        self.attachments_table.setRowCount(len(attachments))
        for index, attachment in enumerate(attachments):
            self.attachments_table.setItem(index, 0, QTableWidgetItem(str(attachment.get("filename") or "")))
            self.attachments_table.setItem(index, 1, QTableWidgetItem(str(attachment.get("mime_type") or "")))
            self.attachments_table.setItem(index, 2, QTableWidgetItem(str(attachment.get("size_bytes") or "")))
            self.attachments_table.setItem(index, 3, QTableWidgetItem(str(attachment.get("sha256") or "")))
            self.attachments_table.setItem(index, 4, QTableWidgetItem(str(attachment.get("md5") or "")))
            self.attachments_table.item(index, 0).setData(Qt.ItemDataRole.UserRole, attachment.get("local_path"))

        self.preview_tabs.setCurrentIndex(0)

    def _selected_attachment_path(self) -> Optional[Path]:
        row = self.attachments_table.currentRow()
        if row < 0:
            return None
        item = self.attachments_table.item(row, 0)
        if item is None:
            return None
        path = item.data(Qt.ItemDataRole.UserRole)
        if not path:
            return None
        file_path = Path(str(path))
        return file_path if file_path.is_file() else None

    def _open_attachment(self, item: QTableWidgetItem) -> None:
        path = item.data(Qt.ItemDataRole.UserRole)
        if path:
            self._open_path(Path(str(path)))

    def _open_selected_attachment(self) -> None:
        path = self._selected_attachment_path()
        if path:
            self._open_path(path)

    def _export_selected_attachment(self) -> None:
        path = self._selected_attachment_path()
        if not path:
            return
        from PySide6.QtWidgets import QFileDialog

        dest, _ = QFileDialog.getSaveFileName(self, "Export Attachment", path.name)
        if not dest:
            return
        Path(dest).write_bytes(path.read_bytes())

    @staticmethod
    def _open_path(file_path: Path) -> None:
        if not file_path.is_file():
            return
        if sys.platform.startswith("win"):
            subprocess.run(["explorer", str(file_path)], check=False)
        elif sys.platform == "darwin":
            subprocess.run(["open", str(file_path)], check=False)
        else:
            subprocess.run(["xdg-open", str(file_path)], check=False)

    def _request_import_more(self) -> None:
        self.import_more_requested.emit()

    def _export_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("Export Selected Message (.eml)", self._export_selected_message)
        menu.addAction("Export Current Source (.mbox)", lambda: self._export_current_source("mbox"))
        menu.addAction("Export Current Source (.csv)", lambda: self._export_current_source("csv"))
        menu.addAction("Export Current Source (EML ZIP)", lambda: self._export_current_source("eml_zip"))
        button = self.sender()
        if isinstance(button, QPushButton):
            menu.exec(button.mapToGlobal(button.rect().bottomLeft()))
        else:
            menu.exec(self.mapToGlobal(self.rect().center()))

    def _export_selected_message(self) -> None:
        if self._selected_message_id is None:
            QMessageBox.information(self, "Export", "Select a message first.")
            return
        from PySide6.QtWidgets import QFileDialog

        dest, _ = QFileDialog.getSaveFileName(self, "Export Message", "message.eml", "Email (*.eml)")
        if not dest:
            return
        try:
            self.engine.export_message(self._selected_message_id, Path(dest))
            QMessageBox.information(self, "Export", f"Message exported to:\n{dest}")
        except Exception as exc:
            QMessageBox.warning(self, "Export Failed", str(exc))

    def _export_current_source(self, fmt: str) -> None:
        import_key = self._current_import_key or "legacy"
        from PySide6.QtWidgets import QFileDialog

        if fmt == "mbox":
            dest, _ = QFileDialog.getSaveFileName(self, "Export Mail Source", "export.mbox", "MBOX (*.mbox)")
        elif fmt == "csv":
            dest, _ = QFileDialog.getSaveFileName(self, "Export Mail Source", "export.csv", "CSV (*.csv)")
        else:
            dest, _ = QFileDialog.getSaveFileName(self, "Export Mail Source", "export_eml.zip", "ZIP (*.zip)")
        if not dest:
            return
        try:
            self.engine.export_source(import_key, Path(dest), format=fmt)
            QMessageBox.information(self, "Export", f"Export complete:\n{dest}")
        except Exception as exc:
            QMessageBox.warning(self, "Export Failed", str(exc))
