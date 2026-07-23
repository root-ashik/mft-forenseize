from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from database.case_manager import list_cases
from ui.branding import VISIBLE_APP_MOTTO, VISIBLE_APP_TAGLINE, load_brand_logo
from ui.developer_signature import BrandTitleLabel


class WelcomeScreen(QWidget):
    new_case_requested = Signal()
    open_existing_case_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()
        self.refresh_recent_cases()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 36, 40, 36)
        layout.setSpacing(28)

        header = QHBoxLayout()
        brand = QVBoxLayout()

        logo_row = QHBoxLayout()
        logo_mark = QLabel()
        logo_mark.setObjectName("logo-mark")
        logo_mark.setFixedSize(64, 64)
        logo_mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo_pixmap = load_brand_logo(size=64)
        if not logo_pixmap.isNull():
            logo_mark.setPixmap(logo_pixmap)
        else:
            logo_mark.setText("FS")

        title_block = QVBoxLayout()
        title = BrandTitleLabel(size_pt=30)
        subtitle = QLabel(VISIBLE_APP_TAGLINE)
        subtitle.setObjectName("subtitle")
        motto = QLabel(VISIBLE_APP_MOTTO)
        motto.setObjectName("muted")
        title_block.addWidget(title)
        title_block.addWidget(subtitle)
        title_block.addWidget(motto)
        logo_row.addWidget(logo_mark)
        logo_row.addLayout(title_block)
        logo_row.addStretch()
        brand.addLayout(logo_row)
        header.addLayout(brand)
        layout.addLayout(header)

        content = QGridLayout()
        content.setHorizontalSpacing(24)
        content.setVerticalSpacing(24)

        action_card = QFrame(self)
        action_card.setObjectName("card")
        action_layout = QVBoxLayout(action_card)
        action_layout.setContentsMargins(28, 28, 28, 28)
        action_layout.setSpacing(18)

        action_title = QLabel("Case Workspace")
        action_title.setObjectName("page-title")
        action_copy = QLabel("Start a fresh case or pick up where you left off.")
        action_copy.setObjectName("subtitle")
        action_copy.setWordWrap(True)
        action_layout.addWidget(action_title)
        action_layout.addWidget(action_copy)
        action_layout.addStretch()

        new_case_btn = QPushButton("New Case")
        new_case_btn.setObjectName("primary-btn")
        new_case_btn.setMinimumHeight(48)
        new_case_btn.clicked.connect(self.new_case_requested.emit)
        action_layout.addWidget(new_case_btn)

        open_case_btn = QPushButton("Open Existing Case")
        open_case_btn.setMinimumHeight(48)
        open_case_btn.clicked.connect(self.open_existing_case_requested.emit)
        action_layout.addWidget(open_case_btn)

        recent_card = QFrame(self)
        recent_card.setObjectName("card")
        recent_layout = QVBoxLayout(recent_card)
        recent_layout.setContentsMargins(24, 24, 24, 24)
        recent_layout.setSpacing(14)

        recent_title = QLabel("Recent Cases")
        recent_title.setObjectName("section-title")
        self.recent_cases = QListWidget(self)
        self.recent_cases.itemDoubleClicked.connect(lambda _item: self.open_existing_case_requested.emit())
        recent_layout.addWidget(recent_title)
        recent_layout.addWidget(self.recent_cases)

        content.addWidget(action_card, 0, 0)
        content.addWidget(recent_card, 0, 1)
        content.setColumnStretch(0, 2)
        content.setColumnStretch(1, 3)
        layout.addLayout(content, stretch=1)

    def refresh_recent_cases(self):
        self.recent_cases.clear()
        for case in list_cases()[:8]:
            case_number = case.get("case_number", "Unknown")
            case_name = case.get("case_name", "Unknown")
            examiner = case.get("examiner_name", "-")
            created = case.get("created_at", "-")
            self.recent_cases.addItem(f"{case_number}  |  {case_name}  |  {examiner}  |  {created}")

        if self.recent_cases.count() == 0:
            self.recent_cases.addItem("No recent cases found")
