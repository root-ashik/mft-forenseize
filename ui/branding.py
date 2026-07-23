"""Visible application branding — internal code and folders remain MFT-Pro."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtGui import QPainter, QPixmap
    from PySide6.QtWidgets import QLabel

VISIBLE_APP_NAME = "ForenSeize XTract"
VISIBLE_APP_TAGLINE = "Digital forensics workspace"
VISIBLE_APP_MOTTO = "Pull evidence together without the clutter."
VISIBLE_APP_SHORT = f"{VISIBLE_APP_NAME} — {VISIBLE_APP_TAGLINE}"
VISIBLE_WINDOW_TITLE = VISIBLE_APP_SHORT
VISIBLE_SPLASH_STATUS = "Starting up"
VISIBLE_SPLASH_FOOTER = "Operates in digital forensics"
VISIBLE_ABOUT_LINES = (
    VISIBLE_APP_TAGLINE,
    VISIBLE_APP_MOTTO,
    "",
    "Mobile, mail, browser, and device evidence in one place.",
)

BRAND_FONT_FAMILY = '"Segoe UI", "Calibri", "Trebuchet MS", sans-serif'
BRAND_ACCENT = "#3B9DFF"
BRAND_ACCENT_LIGHT = "#6BB8FF"
BRAND_TEXT = "#F4F8FF"
BRAND_MUTED = "#A8C0DC"


def brand_logo_path() -> Path:
    return Path(__file__).resolve().parents[1] / "assets" / "branding" / "forenseize-logo.png"


def load_brand_logo(*, size: int = 220) -> "QPixmap":
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPixmap

    path = brand_logo_path()
    if not path.is_file():
        return QPixmap()
    pixmap = QPixmap(str(path))
    if pixmap.isNull():
        return QPixmap()
    return pixmap.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def brand_title_html(*, size_pt: int = 26) -> str:
    """Rich-text product mark for ForenSeize XTract."""
    return (
        f'<span style="font-family:{BRAND_FONT_FAMILY}; font-size:{size_pt}pt; font-weight:600; '
        f'letter-spacing:0.4px; color:{BRAND_TEXT};">'
        f'Foren<span style="color:{BRAND_ACCENT}; font-weight:700;">Seize</span> '
        f'<span style="color:{BRAND_ACCENT_LIGHT}; font-weight:700;">XTract</span>'
        f"</span>"
    )


def apply_brand_title(label: "QLabel", *, size_pt: int = 26, object_name: str = "brand-title") -> None:
    from PySide6.QtCore import Qt

    label.setObjectName(object_name)
    label.setTextFormat(Qt.TextFormat.RichText)
    label.setText(brand_title_html(size_pt=size_pt))


def paint_brand_title(
    painter: "QPainter",
    x: int,
    y: int,
    *,
    base_size: int = 30,
) -> None:
    from PySide6.QtGui import QColor, QFont, QFontMetrics

    white = QColor(BRAND_TEXT)
    accent = QColor(BRAND_ACCENT)
    accent_light = QColor(BRAND_ACCENT_LIGHT)
    font_main = QFont("Segoe UI", base_size, QFont.Weight.DemiBold)
    font_accent = QFont("Segoe UI", base_size, QFont.Weight.Bold)

    painter.setFont(font_main)
    painter.setPen(white)
    foren_width = QFontMetrics(font_main).horizontalAdvance("Foren")
    painter.drawText(x, y, "Foren")

    painter.setFont(font_accent)
    painter.setPen(accent)
    seize_width = QFontMetrics(font_accent).horizontalAdvance("Seize")
    painter.drawText(x + foren_width, y, "Seize")

    painter.setPen(accent_light)
    painter.drawText(x + foren_width + seize_width + 6, y, "XTract")


def window_title(suffix: str = "") -> str:
    if suffix:
        return f"{VISIBLE_APP_NAME} — {suffix}"
    return VISIBLE_WINDOW_TITLE
