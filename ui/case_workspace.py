from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class CaseWorkspace(QWidget):
    def __init__(self, case_data=None, parent=None):
        super().__init__(parent)
        self.case_data = case_data or {}
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 30, 30, 30)
        layout.setSpacing(16)

        title = QLabel("Case Workspace")
        title.setStyleSheet("font-size: 22px; font-weight: 700;")
        layout.addWidget(title)

        self.case_number_label = QLabel(f"Case Number: {self.case_data.get('case_number', '-')}")
        self.examiner_label = QLabel(f"Examiner: {self.case_data.get('examiner_name', '-')}")
        self.created_label = QLabel(f"Created: {self.case_data.get('created_at', '-')}")

        for label in [self.case_number_label, self.examiner_label, self.created_label]:
            label.setAlignment(Qt.AlignLeft)
            layout.addWidget(label)

        layout.addSpacing(20)

        add_device_btn = QPushButton("Add Device")
        add_device_btn.clicked.connect(self._show_placeholder)
        layout.addWidget(add_device_btn)

        view_evidence_btn = QPushButton("View Evidence")
        view_evidence_btn.clicked.connect(self._show_placeholder)
        layout.addWidget(view_evidence_btn)

        reports_btn = QPushButton("Reports")
        reports_btn.clicked.connect(self._show_placeholder)
        layout.addWidget(reports_btn)

        layout.addStretch()

    def _show_placeholder(self):
        QMessageBox.information(self, "Phase 1", "Device acquisition and detailed evidence views will be implemented in a later phase.")
