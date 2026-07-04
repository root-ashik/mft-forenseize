from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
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

from database.case_manager import create_case


class CaseWizard(QWidget):
    case_created = Signal(dict)
    cancelled = Signal()
    back_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self):
        page_layout = QVBoxLayout(self)
        page_layout.setContentsMargins(40, 36, 40, 36)
        page_layout.setSpacing(20)

        title = QLabel("New Case")
        title.setObjectName("page-title")
        subtitle = QLabel("Capture case metadata before acquisition begins.")
        subtitle.setObjectName("subtitle")
        page_layout.addWidget(title)
        page_layout.addWidget(subtitle)

        card = QFrame(self)
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(28, 28, 28, 28)
        card_layout.setSpacing(20)

        section = QLabel("Case Information")
        section.setObjectName("section-title")
        card_layout.addWidget(section)

        form_layout = QFormLayout()
        form_layout.setSpacing(14)
        form_layout.setLabelAlignment(Qt.AlignRight)

        self.case_name_input = QLineEdit()
        self.case_name_input.setPlaceholderText("Investigation name")
        self.case_number_input = QLineEdit()
        self.case_number_input.setPlaceholderText("Case identifier")
        self.examiner_name_input = QLineEdit()
        self.examiner_name_input.setPlaceholderText("Examiner full name")
        self.organization_input = QLineEdit()
        self.organization_input.setPlaceholderText("Agency or organization")
        self.description_input = QTextEdit()
        self.description_input.setPlaceholderText("Case notes, warrant scope, or intake details")
        self.description_input.setMinimumHeight(150)

        form_layout.addRow("Case Name", self.case_name_input)
        form_layout.addRow("Case Number", self.case_number_input)
        form_layout.addRow("Examiner", self.examiner_name_input)
        form_layout.addRow("Organization", self.organization_input)
        form_layout.addRow("Description", self.description_input)
        card_layout.addLayout(form_layout)

        button_layout = QHBoxLayout()
        self.back_btn = QPushButton("Back")
        self.next_btn = QPushButton("Create Case")
        self.next_btn.setObjectName("primary-btn")
        self.cancel_btn = QPushButton("Cancel")

        self.back_btn.clicked.connect(self.back_requested.emit)
        self.cancel_btn.clicked.connect(self.cancelled.emit)
        self.next_btn.clicked.connect(self.handle_next)

        button_layout.addWidget(self.back_btn)
        button_layout.addStretch()
        button_layout.addWidget(self.cancel_btn)
        button_layout.addWidget(self.next_btn)
        card_layout.addLayout(button_layout)

        page_layout.addWidget(card)
        page_layout.addStretch()

    def reset_form(self):
        self.case_name_input.clear()
        self.case_number_input.clear()
        self.examiner_name_input.clear()
        self.organization_input.clear()
        self.description_input.clear()

    def handle_next(self):
        case_data = {
            "case_name": self.case_name_input.text().strip(),
            "case_number": self.case_number_input.text().strip(),
            "examiner_name": self.examiner_name_input.text().strip(),
            "organization": self.organization_input.text().strip(),
            "description": self.description_input.toPlainText().strip(),
        }

        if not case_data["case_name"]:
            QMessageBox.warning(self, "Validation Error", "Case Name is required.")
            return

        if not case_data["case_number"]:
            QMessageBox.warning(self, "Validation Error", "Case Number is required.")
            return

        if not case_data["examiner_name"]:
            QMessageBox.warning(self, "Validation Error", "Examiner Name is required.")
            return

        try:
            created_case = create_case(case_data)
            self.case_created.emit(created_case)
        except FileExistsError:
            QMessageBox.warning(
                self,
                "Case Already Exists",
                f"Case '{case_data['case_number']}' already exists.\n\nUse another Case Number.",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Case Creation Failed", str(exc))
