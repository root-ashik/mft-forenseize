"""Visible application branding — internal code remains MFT-Pro."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtGui import QPainter
    from PySide6.QtWidgets import QLabel

VISIBLE_APP_NAME = "ONE4ALL"
VISIBLE_APP_TAGLINE = "Digital Investigation Platform"
VISIBLE_APP_MOTTO = "One platform. Every artifact."
VISIBLE_APP_SHORT = f"{VISIBLE_APP_NAME} — {VISIBLE_APP_TAGLINE}"
VISIBLE_WINDOW_TITLE = VISIBLE_APP_SHORT
VISIBLE_SPLASH_STATUS = "Initializing"
VISIBLE_ABOUT_LINES = (
    VISIBLE_APP_TAGLINE,
    VISIBLE_APP_MOTTO,
    "",
    "Unified mobile, mail, browser, and digital evidence analysis.",
)

BRAND_ACCENT = "#4DA3FF"
BRAND_TEXT = "#F4F8FF"
BRAND_MUTED = "#9BB4D1"


def brand_title_html(*, size_pt: int = 26) -> str:
    """Rich-text product mark: ONE4ALL with accent on the 4."""
    return (
        f'<span style="font-size:{size_pt}pt; font-weight:700; letter-spacing:1px; color:{BRAND_TEXT};">'
        f'ONE<span style="color:{BRAND_ACCENT}; font-weight:800; font-size:{size_pt + 2}pt;">4</span>ALL'
        f"</span>"
    )


def apply_brand_title(label: "QLabel", *, size_pt: int = 26, object_name: str = "brand-title") -> None:
    """Apply the styled ONE4ALL mark to a QLabel."""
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
    """Draw ONE4ALL with accent styling (splash / custom surfaces)."""
    from PySide6.QtGui import QColor, QFont, QFontMetrics

    white = QColor(BRAND_TEXT)
    accent = QColor(BRAND_ACCENT)
    font_main = QFont("Segoe UI", base_size, QFont.Weight.Bold)
    font_accent = QFont("Segoe UI", base_size + 6, QFont.Weight.ExtraBold)

    painter.setFont(font_main)
    painter.setPen(white)
    one_width = QFontMetrics(font_main).horizontalAdvance("ONE")
    painter.drawText(x, y, "ONE")

    painter.setFont(font_accent)
    painter.setPen(accent)
    four_width = QFontMetrics(font_accent).horizontalAdvance("4")
    painter.drawText(x + one_width - 4, y + 2, "4")

    painter.setFont(font_main)
    painter.setPen(white)
    painter.drawText(x + one_width + four_width - 8, y, "ALL")


def window_title(suffix: str = "") -> str:
    if suffix:
        return f"{VISIBLE_APP_NAME} — {suffix}"
    return VISIBLE_WINDOW_TITLE
