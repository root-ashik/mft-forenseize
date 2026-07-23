"""Animated ForenSeize XTract splash screen."""

from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve,
    QParallelAnimationGroup,
    Property,
    QPropertyAnimation,
    Qt,
)
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QApplication, QWidget

from ui.branding import (
    VISIBLE_APP_NAME,
    VISIBLE_APP_TAGLINE,
    VISIBLE_SPLASH_FOOTER,
    VISIBLE_SPLASH_STATUS,
    load_brand_logo,
)


class ForensicSplashScreen(QWidget):
    """Frameless splash with logo reveal, glow pulse, and soft typography."""

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.SplashScreen
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self._pulse = 0.0
        self._logo_scale = 0.62
        self._logo_opacity = 0.0
        self._text_opacity = 0.0
        self._logo = load_brand_logo(size=260)
        self.setFixedSize(700, 440)

        self._pulse_anim = QPropertyAnimation(self, b"pulse")
        self._pulse_anim.setDuration(1200)
        self._pulse_anim.setStartValue(0.0)
        self._pulse_anim.setEndValue(1.0)
        self._pulse_anim.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._pulse_anim.setLoopCount(-1)

        scale_anim = QPropertyAnimation(self, b"logoScale")
        scale_anim.setDuration(900)
        scale_anim.setStartValue(0.62)
        scale_anim.setEndValue(1.0)
        scale_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        logo_fade = QPropertyAnimation(self, b"logoOpacity")
        logo_fade.setDuration(780)
        logo_fade.setStartValue(0.0)
        logo_fade.setEndValue(1.0)
        logo_fade.setEasingCurve(QEasingCurve.Type.OutCubic)

        text_fade = QPropertyAnimation(self, b"textOpacity")
        text_fade.setDuration(650)
        text_fade.setStartValue(0.0)
        text_fade.setEndValue(1.0)
        text_fade.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._intro = QParallelAnimationGroup(self)
        self._intro.addAnimation(scale_anim)
        self._intro.addAnimation(logo_fade)
        self._intro.addAnimation(text_fade)
        self._intro.start()
        self._pulse_anim.start()

    def get_pulse(self) -> float:
        return self._pulse

    def set_pulse(self, value: float) -> None:
        self._pulse = value
        self.update()

    pulse = Property(float, get_pulse, set_pulse)

    def get_logo_scale(self) -> float:
        return self._logo_scale

    def set_logo_scale(self, value: float) -> None:
        self._logo_scale = value
        self.update()

    logoScale = Property(float, get_logo_scale, set_logo_scale)

    def get_logo_opacity(self) -> float:
        return self._logo_opacity

    def set_logo_opacity(self, value: float) -> None:
        self._logo_opacity = max(0.0, min(1.0, value))
        self.update()

    logoOpacity = Property(float, get_logo_opacity, set_logo_opacity)

    def get_text_opacity(self) -> float:
        return self._text_opacity

    def set_text_opacity(self, value: float) -> None:
        self._text_opacity = max(0.0, min(1.0, value))
        self.update()

    textOpacity = Property(float, get_text_opacity, set_text_opacity)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        grad = QLinearGradient(0, 0, self.width(), self.height())
        grad.setColorAt(0.0, QColor("#040E1A"))
        grad.setColorAt(0.5, QColor("#0A2342"))
        grad.setColorAt(1.0, QColor("#061528"))
        painter.fillRect(self.rect(), grad)

        center_x = self.width() // 2
        logo_y = 72

        glow = QColor("#2F6DF6")
        glow.setAlphaF(0.12 + 0.18 * self._pulse)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        glow_size = int(250 * self._logo_scale)
        painter.drawEllipse(center_x - glow_size // 2, logo_y - 8, glow_size, glow_size)

        if not self._logo.isNull():
            painter.setOpacity(self._logo_opacity)
            target = int(220 * self._logo_scale)
            scaled = self._logo.scaled(
                target,
                target,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = center_x - scaled.width() // 2
            y = logo_y + (220 - scaled.height()) // 2
            painter.drawPixmap(x, y, scaled)
            painter.setOpacity(1.0)

        painter.setOpacity(self._text_opacity)
        title_font = QFont("Segoe UI", 22, QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(QColor("#F4F8FF"))
        title_rect = painter.fontMetrics().boundingRect(VISIBLE_APP_NAME)
        painter.drawText(center_x - title_rect.width() // 2, logo_y + 248, VISIBLE_APP_NAME)

        sub_font = QFont("Calibri", 13)
        sub_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        painter.setFont(sub_font)
        painter.setPen(QColor("#A8C0DC"))
        tag_rect = painter.fontMetrics().boundingRect(VISIBLE_APP_TAGLINE)
        painter.drawText(center_x - tag_rect.width() // 2, logo_y + 276, VISIBLE_APP_TAGLINE)

        footer_font = QFont("Calibri", 11)
        painter.setFont(footer_font)
        painter.setPen(QColor("#6E8FB8"))
        footer_rect = painter.fontMetrics().boundingRect(VISIBLE_SPLASH_FOOTER)
        painter.drawText(center_x - footer_rect.width() // 2, logo_y + 300, VISIBLE_SPLASH_FOOTER)

        painter.setOpacity(1.0)
        status_font = QFont("Segoe UI", 10)
        painter.setFont(status_font)
        painter.setPen(QColor("#6E8FB8"))
        dots = "." * (1 + int(self._pulse * 3) % 4)
        painter.drawText(56, self.height() - 72, f"{VISIBLE_SPLASH_STATUS}{dots}")

        bar_w = self.width() - 112
        bar_x = 56
        bar_y = self.height() - 48
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#17395C"))
        painter.drawRoundedRect(bar_x, bar_y, bar_w, 6, 3, 3)
        fill_w = int(bar_w * (0.35 + 0.25 * self._pulse))
        painter.setBrush(QColor("#2F6DF6"))
        painter.drawRoundedRect(bar_x, bar_y, max(8, fill_w), 6, 3, 3)

        painter.setPen(QPen(QColor("#2F6DF6"), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(24, 24, self.width() - 48, self.height() - 48, 18, 18)
        painter.end()

    def finish_and_close(self, main_window) -> None:
        self._intro.stop()
        self._pulse_anim.stop()
        self.close()
        if main_window is not None:
            main_window.raise_()
            main_window.activateWindow()


def show_splash(app: QApplication) -> ForensicSplashScreen:
    splash = ForensicSplashScreen()
    screen = app.primaryScreen()
    if screen is not None:
        geo = screen.availableGeometry()
        splash.move(
            geo.center().x() - splash.width() // 2,
            geo.center().y() - splash.height() // 2,
        )
    splash.show()
    app.processEvents()
    return splash
