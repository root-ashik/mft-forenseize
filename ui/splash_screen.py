"""Premium forensic splash screen for ONE4ALL."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, Property, QPropertyAnimation, Qt
from PySide6.QtGui import QFont, QLinearGradient, QPainter, QPen, QColor
from PySide6.QtWidgets import QApplication, QWidget

from ui.branding import VISIBLE_APP_TAGLINE, VISIBLE_SPLASH_STATUS, paint_brand_title


class ForensicSplashScreen(QWidget):
    """Fast-start frameless splash with dark forensic styling."""

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.SplashScreen
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self._pulse = 0.0
        self.setFixedSize(640, 380)

        self._anim = QPropertyAnimation(self, b"pulse")
        self._anim.setDuration(900)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._anim.setLoopCount(-1)
        self._anim.start()

    def get_pulse(self) -> float:
        return self._pulse

    def set_pulse(self, value: float) -> None:
        self._pulse = value
        self.update()

    pulse = Property(float, get_pulse, set_pulse)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        grad = QLinearGradient(0, 0, self.width(), self.height())
        grad.setColorAt(0.0, QColor("#050D18"))
        grad.setColorAt(0.55, QColor("#0A2342"))
        grad.setColorAt(1.0, QColor("#071E36"))
        painter.fillRect(self.rect(), grad)

        accent = QColor("#2F6DF6")
        accent.setAlphaF(0.25 + 0.15 * self._pulse)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        painter.drawRoundedRect(28, 28, self.width() - 56, self.height() - 56, 18, 18)

        painter.setPen(QPen(QColor("#2F6DF6"), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(28, 28, self.width() - 56, self.height() - 56, 18, 18)

        paint_brand_title(painter, 56, 118, base_size=32)

        sub_font = QFont("Segoe UI", 13)
        painter.setFont(sub_font)
        painter.setPen(QColor("#9BB4D1"))
        painter.drawText(56, 168, VISIBLE_APP_TAGLINE)

        status_font = QFont("Segoe UI", 11)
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
        painter.end()

    def finish_and_close(self, main_window) -> None:
        self._anim.stop()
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
