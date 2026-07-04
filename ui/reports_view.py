from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


class ReportsView(QWidget):
    def __init__(self, case_data=None, parent=None):
        super().__init__(parent)
        self.case_data = case_data or {}
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)

        header = QHBoxLayout()
        title_block = QVBoxLayout()
        title = QLabel("Reports")
        title.setObjectName("page-title")
        subtitle = QLabel("Generate, export, and review case deliverables.")
        subtitle.setObjectName("subtitle")
        title_block.addWidget(title)
        title_block.addWidget(subtitle)
        header.addLayout(title_block)
        header.addStretch()

        generate_btn = QPushButton("Generate Report")
        generate_btn.setObjectName("primary-btn")
        export_btn = QPushButton("Export")
        open_btn = QPushButton("Open Report")
        header.addWidget(generate_btn)
        header.addWidget(export_btn)
        header.addWidget(open_btn)
        layout.addLayout(header)

        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(16)
        reports = [
            ("Case Reports", "Summary, examiner notes, custody events"),
            ("Device Reports", "Device metadata, acquisition status, artifacts"),
            ("Hash Reports", "SHA256 manifest and verification records"),
            ("Timeline Reports", "Created, modified, and acquired timestamps"),
        ]

        for index, (name, description) in enumerate(reports):
            card = QFrame(self)
            card.setObjectName("card")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(20, 18, 20, 18)
            card_layout.setSpacing(10)

            card_title = QLabel(name)
            card_title.setObjectName("section-title")
            card_description = QLabel(description)
            card_description.setObjectName("subtitle")
            card_description.setWordWrap(True)
            status = QLabel("Ready")
            status.setObjectName("badge")

            card_layout.addWidget(card_title)
            card_layout.addWidget(card_description)
            card_layout.addStretch()
            card_layout.addWidget(status)
            grid.addWidget(card, index // 2, index % 2)

        layout.addLayout(grid)
        layout.addStretch()
