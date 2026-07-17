"""Infer mailbox folder labels from paths and message headers."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

_FOLDER_PATTERNS = (
    (re.compile(r"(^|[/\\])(sent|sent items|sent mail)([/\\]|$)", re.I), "Sent"),
    (re.compile(r"(^|[/\\])(drafts?)([/\\]|$)", re.I), "Drafts"),
    (re.compile(r"(^|[/\\])(trash|deleted|bin)([/\\]|$)", re.I), "Trash"),
    (re.compile(r"(^|[/\\])(spam|junk|bulk)([/\\]|$)", re.I), "Spam"),
    (re.compile(r"(^|[/\\])(archive|all mail)([/\\]|$)", re.I), "Archive"),
    (re.compile(r"(^|[/\\])(inbox)([/\\]|$)", re.I), "Inbox"),
)

_STANDARD_FOLDERS = ("Inbox", "Sent", "Drafts", "Trash", "Spam", "Archive")


def infer_folder_from_path(path: Path, default: str = "Inbox") -> str:
    text = str(path).replace("\\", "/")
    for pattern, folder in _FOLDER_PATTERNS:
        if pattern.search(text):
            return folder
    return default


def infer_folder_from_headers(*, sender: str = "", subject: str = "", headers_raw: str = "") -> Optional[str]:
    blob = f"{headers_raw}\n{subject}".lower()
    if "x-folder: sent" in blob or "x-ms-exchange-organization-authas: internal" in blob and "sentitems" in blob:
        return "Sent"
    if "x-folder: drafts" in blob or "x-uniform-type-identifier: com.apple.mail-draft" in blob:
        return "Drafts"
    if "x-folder: trash" in blob or "deleted items" in blob:
        return "Trash"
    if "x-folder: junk" in blob or "x-spam-flag: yes" in blob:
        return "Spam"
    return None


def resolve_folder(path: Path, *, headers_raw: str = "", subject: str = "", sender: str = "") -> str:
    from_headers = infer_folder_from_headers(sender=sender, subject=subject, headers_raw=headers_raw)
    if from_headers:
        return from_headers
    return infer_folder_from_path(path)
