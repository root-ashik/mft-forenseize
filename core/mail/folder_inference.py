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
    blob = headers_raw or ""
    for line in blob.splitlines():
        if line.lower().startswith("x-gmail-labels:"):
            folder = infer_folder_from_gmail_labels(line.split(":", 1)[1])
            if folder:
                return folder
    lowered = f"{blob}\n{subject}".lower()
    if "x-folder: sent" in lowered or "x-ms-exchange-organization-authas: internal" in lowered and "sentitems" in lowered:
        return "Sent"
    if "x-folder: drafts" in lowered or "x-uniform-type-identifier: com.apple.mail-draft" in lowered:
        return "Drafts"
    if "x-folder: trash" in lowered or "deleted items" in lowered:
        return "Trash"
    if "x-folder: junk" in lowered or "x-spam-flag: yes" in lowered:
        return "Spam"
    return None


def infer_folder_from_gmail_labels(labels_value: str) -> Optional[str]:
    """Map Gmail Takeout ``X-Gmail-Labels`` to a standard mailbox folder."""
    labels = [part.strip().lower() for part in labels_value.split(",") if part.strip()]
    if not labels:
        return None
    if any(label in {"trash", "bin"} for label in labels):
        return "Trash"
    if any("spam" in label for label in labels):
        return "Spam"
    if any(label in {"sent", "sent mail"} for label in labels):
        return "Sent"
    if any("draft" in label for label in labels):
        return "Drafts"
    if any(label in {"archive", "archived", "all mail"} for label in labels):
        return "Archive"
    if any(label == "inbox" for label in labels):
        return "Inbox"
    return None


def resolve_folder(path: Path, *, headers_raw: str = "", subject: str = "", sender: str = "") -> str:
    from_headers = infer_folder_from_headers(sender=sender, subject=subject, headers_raw=headers_raw)
    if from_headers:
        return from_headers
    return infer_folder_from_path(path)
