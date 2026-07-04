from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QVBoxLayout, QWidget


class DevicePanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.model_value = QLabel("Not Connected")
        self.manufacturer_value = QLabel("Not Connected")
        self.android_value = QLabel("Not Connected")
        self.serial_value = QLabel("Not Connected")
        self.battery_value = QLabel("Not Connected")
        self.storage_value = QLabel("Not Connected")
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        title = QLabel("Device Information")
        title.setObjectName("section-title")
        layout.addWidget(title)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        fields = [
            ("Model", self.model_value),
            ("Manufacturer", self.manufacturer_value),
            ("Android Version", self.android_value),
            ("Serial Number", self.serial_value),
            ("Battery", self.battery_value),
            ("Storage", self.storage_value),
        ]

        for index, (label_text, value_widget) in enumerate(fields):
            tile = QFrame(self)
            tile.setObjectName("card")
            tile_layout = QVBoxLayout(tile)
            tile_layout.setContentsMargins(16, 14, 16, 14)
            label = QLabel(label_text)
            label.setObjectName("info-label")
            value_widget.setObjectName("info-value")
            value_widget.setWordWrap(True)
            tile_layout.addWidget(label)
            tile_layout.addWidget(value_widget)
            grid.addWidget(tile, index // 2, index % 2)

        layout.addLayout(grid)

    def update_device_info(self, info):
        info = info or {}
        self.model_value.setText(info.get("model", "Not Connected"))
        self.manufacturer_value.setText(info.get("manufacturer", "Not Connected"))
        self.android_value.setText(info.get("android_version", "Not Connected"))
        self.serial_value.setText(info.get("serial", "Not Connected"))
        self.battery_value.setText(info.get("battery", "Not Connected"))
        self.storage_value.setText(info.get("storage", "Not Connected"))
