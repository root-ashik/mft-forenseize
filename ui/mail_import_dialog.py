"""Windows-safe mail import file dialogs."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List, Optional

from PySide6.QtWidgets import QFileDialog, QWidget

# Qt's non-native dialog (required on Windows) uses space-separated globs.
# The native Windows dialog uses semicolons — we avoid it because it hides .mbox files.
_MAIL_EXTENSIONS = ("*.mbox", "*.eml", "*.msg", "*.zip", "*.mhtml", "*.mht", "*.emlx", "*.mail")


def mail_name_filters() -> List[str]:
    supported = " ".join(_MAIL_EXTENSIONS)
    return [
        f"MBOX Archives ({supported.split()[0]})",
        f"All Supported Mail ({supported})",
        "EML Messages (*.eml)",
        "Outlook MSG (*.msg)",
        "ZIP Archives (*.zip)",
        "Web Mail (*.mhtml *.mht)",
        "All Files (*.*)",
    ]


# Kept for tests — first filter line targets MBOX explicitly.
MAIL_FILE_FILTER = ";;".join(mail_name_filters())


def _default_import_dir() -> str:
    downloads = Path.home() / "Downloads"
    if downloads.is_dir():
        return str(downloads)
    return str(Path.home())


def _configure_mail_dialog(dialog: QFileDialog) -> None:
    dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
    dialog.setNameFilters(mail_name_filters())
    dialog.selectNameFilter(mail_name_filters()[0])
    if sys.platform == "win32":
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)


def pick_mail_file(parent: QWidget, *, title: str = "Import Mail Evidence") -> Optional[str]:
    dialog = QFileDialog(parent, title, _default_import_dir())
    _configure_mail_dialog(dialog)
    if dialog.exec() != QFileDialog.DialogCode.Accepted:
        return None
    files = dialog.selectedFiles()
    return files[0] if files else None


def pick_mail_folder(
    parent: QWidget,
    *,
    title: str = "Import Mail Folder (Maildir / export)",
) -> Optional[str]:
    dialog = QFileDialog(parent, title, _default_import_dir())
    dialog.setFileMode(QFileDialog.FileMode.Directory)
    dialog.setOption(QFileDialog.Option.ShowDirsOnly, True)
    if sys.platform == "win32":
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
    if dialog.exec() != QFileDialog.DialogCode.Accepted:
        return None
    files = dialog.selectedFiles()
    return files[0] if files else None
