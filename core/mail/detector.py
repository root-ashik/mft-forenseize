"""Detect mail archive formats for forensic import."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

_FORMATS = {
    ".mbox": "mbox",
    ".eml": "eml",
    ".msg": "msg",
    ".pst": "pst",
    ".ost": "ost",
    ".mhtml": "mhtml",
    ".mht": "mht",
    ".emlx": "emlx",
    ".mail": "eml",
}


def detect_mail_format(path: Path) -> str:
    """Return format key: mbox, eml, msg, maildir, pst, ost, rfc822, zip, unknown."""
    if path.is_dir():
        children = {child.name for child in path.iterdir()}
        if {"cur", "new", "tmp"} & children:
            return "maildir"
        if any(child.suffix.lower() == ".mbox" for child in path.rglob("*") if child.is_file()):
            return "mbox"
        if any(child.suffix.lower() in {".eml", ".msg"} for child in path.rglob("*") if child.is_file()):
            return "folder"
        return "maildir"
    suffix = path.suffix.lower()
    if suffix == ".zip":
        return "zip"
    if suffix in _FORMATS:
        return _FORMATS[suffix]
    if suffix in {".mail", ""}:
        try:
            head = path.read_bytes()[:256]
            if head.startswith(b"From "):
                return "mbox"
            if b"Received:" in head or b"Message-ID:" in head or b"From:" in head:
                return "rfc822"
        except OSError:
            pass
    name = path.name.lower()
    if "takeout" in str(path).lower() and path.suffix.lower() in {".mbox", ".zip"}:
        return "mbox" if path.suffix.lower() == ".mbox" else "zip"
    if "thunderbird" in str(path).lower() or name.endswith(".msf"):
        return "mbox"
    return "unknown"
