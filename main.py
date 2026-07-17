import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QStackedWidget,
)

from ui.branding import VISIBLE_APP_NAME, VISIBLE_APP_TAGLINE, VISIBLE_WINDOW_TITLE
from database.case_manager import list_cases, load_case
from ui.case_wizard import CaseWizard
from ui.dashboard import DashboardWindow
from ui.welcome_screen import WelcomeScreen
from ui.splash_screen import show_splash
from core.debug.crash_handler import install_crash_handlers
from core.debug.safe_ui import install_qt_exception_hook


def _warn_missing_whatsapp_decrypt_deps() -> None:
    try:
        from core.messaging.whatsapp_backup_decrypt import missing_decrypt_dependencies

        message = missing_decrypt_dependencies()
        if message:
            from core.utils.logger import get_logger

            get_logger(__name__).warning("WhatsApp decrypt dependencies missing at startup")
    except Exception:
        pass


def apply_global_theme(app):
    theme_path = Path(__file__).resolve().parent / "assets" / "styles" / "theme.qss"
    if theme_path.exists():
        app.setStyleSheet(theme_path.read_text(encoding="utf-8"))


class MFTProApp(QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowTitle(VISIBLE_WINDOW_TITLE)
        self.resize(1200, 800)

        self.current_case = None
        self.dashboard = None

        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)

        # Welcome Screen
        self.welcome_screen = WelcomeScreen()
        self.welcome_screen.new_case_requested.connect(
            self.show_case_wizard
        )
        self.welcome_screen.open_existing_case_requested.connect(
            self.show_existing_cases
        )

        # Case Wizard
        self.case_wizard = CaseWizard()
        self.case_wizard.case_created.connect(
            self.open_dashboard
        )
        self.case_wizard.cancelled.connect(
            self.show_welcome
        )
        self.case_wizard.back_requested.connect(
            self.show_welcome
        )

        self.stack.addWidget(self.welcome_screen)
        self.stack.addWidget(self.case_wizard)

        self.show_welcome()

    def show_welcome(self):
        self.stack.setCurrentWidget(
            self.welcome_screen
        )

    def show_case_wizard(self):
        self.case_wizard.reset_form()
        self.stack.setCurrentWidget(
            self.case_wizard
        )

    def show_existing_cases(self):
        cases = list_cases()

        if not cases:
            QMessageBox.information(
                self,
                "No Cases Found",
                "No previous cases were found.",
            )
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("Open Existing Case")
        dialog.resize(500, 400)

        layout = QVBoxLayout(dialog)

        list_widget = QListWidget()

        for case in cases:
            case_number = case.get(
                "case_number",
                "Unknown"
            )

            case_name = case.get(
                "case_name",
                "Unknown"
            )

            item = QListWidgetItem(
                f"{case_number} - {case_name}"
            )

            item.setData(
                Qt.UserRole,
                case_number
            )

            list_widget.addItem(item)

        open_btn = QPushButton(
            "Open Selected Case"
        )

        open_btn.clicked.connect(
            lambda: self._open_selected_case(
                list_widget,
                dialog
            )
        )

        layout.addWidget(list_widget)
        layout.addWidget(open_btn)

        dialog.exec()

    def _open_selected_case(
        self,
        list_widget,
        dialog
    ):
        current_item = list_widget.currentItem()

        if not current_item:
            QMessageBox.warning(
                self,
                "No Selection",
                "Please select a case."
            )
            return

        case_number = current_item.data(
            Qt.UserRole
        )

        case_data = load_case(
            case_number
        )

        if case_data:
            dialog.accept()
            self.open_dashboard(
                case_data
            )

    def open_dashboard(
        self,
        case_data
    ):
        """
        Called after:
        - New case creation
        - Opening an existing case
        """

        self.current_case = case_data

        self.dashboard = DashboardWindow(
            case_data=case_data
        )

        self.dashboard.setAttribute(Qt.WA_DeleteOnClose, True)
        self.dashboard.show()

        self.close()


def main():
    install_crash_handlers()
    _warn_missing_whatsapp_decrypt_deps()
    app = QApplication(sys.argv)
    app.setApplicationName(VISIBLE_APP_NAME)
    app.setApplicationDisplayName(VISIBLE_APP_NAME)
    app.setOrganizationName(VISIBLE_APP_NAME)
    app.setQuitOnLastWindowClosed(True)
    install_qt_exception_hook()
    apply_global_theme(app)

    splash = show_splash(app)
    window = MFTProApp()
    splash.finish_and_close(window)
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
