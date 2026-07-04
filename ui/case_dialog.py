import json
import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


class CaseDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Create New Case")
        self.resize(560, 420)
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)

        form_layout = QFormLayout()
        form_layout.setSpacing(12)

        self.case_name_input = QLineEdit(self)
        self.investigator_input = QLineEdit(self)
        self.case_number_input = QLineEdit(self)
        self.description_input = QTextEdit(self)
        self.output_folder_input = QLineEdit(self)
        self.output_folder_input.setReadOnly(True)

        form_layout.addRow("Case Name", self.case_name_input)
        form_layout.addRow("Investigator", self.investigator_input)
        form_layout.addRow("Case Number", self.case_number_input)
        form_layout.addRow("Description", self.description_input)
        form_layout.addRow("Output Folder", self.output_folder_input)

        layout.addLayout(form_layout)

        browse_btn = QPushButton("Browse")
        browse_btn.clicked.connect(self.select_output_folder)
        layout.addWidget(browse_btn, alignment=Qt.AlignRight)

        button_layout = QHBoxLayout()
        create_btn = QPushButton("Create Case")
        create_btn.clicked.connect(self.create_case)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)

        button_layout.addStretch()
        button_layout.addWidget(create_btn)
        button_layout.addWidget(cancel_btn)
        layout.addLayout(button_layout)

    def select_output_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Output Folder")
        if folder:
            self.output_folder_input.setText(folder)

    def create_case(self):
        case_name = self.case_name_input.text().strip()
        investigator = self.investigator_input.text().strip()
        case_number = self.case_number_input.text().strip()
        description = self.description_input.toPlainText().strip()
        output_folder = self.output_folder_input.text().strip()

        if not case_name or not investigator or not case_number:
            QMessageBox.warning(self, "Missing Fields", "Please fill in Case Name, Investigator, and Case Number.")
            return

        if not output_folder:
            output_folder = str(Path.cwd() / "cases")

        case_dir = Path(output_folder) / case_number
        evidence_dir = case_dir / "evidence"
        exports_dir = case_dir / "exports"
        reports_dir = case_dir / "reports"
        logs_dir = case_dir / "logs"

        try:
            evidence_dir.mkdir(parents=True, exist_ok=True)
            exports_dir.mkdir(parents=True, exist_ok=True)
            reports_dir.mkdir(parents=True, exist_ok=True)
            logs_dir.mkdir(parents=True, exist_ok=True)

            case_data = {
                "case_name": case_name,
                "investigator": investigator,
                "case_number": case_number,
                "description": description,
                "output_folder": str(case_dir),
            }

            case_file = case_dir / "case.json"
            with case_file.open("w", encoding="utf-8") as f:
                json.dump(case_data, f, indent=2)

            QMessageBox.information(self, "Case Created", f"Case created successfully at {case_dir}")
            self.accept()
        except Exception as exc:
            QMessageBox.critical(self, "Error", f"Failed to create case: {exc}")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    dialog = CaseDialog()
    dialog.show()
    sys.exit(app.exec())
