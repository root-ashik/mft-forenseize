"""Detect mail export source profiles from paths (auto format identification)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class MailSourceProfile:
    key: str
    label: str
    description: str


_PROFILES = (
    MailSourceProfile("gmail_takeout", "Gmail Takeout", "Google Takeout Mail export"),
    MailSourceProfile("thunderbird", "Thunderbird Profile", "Mozilla Thunderbird local mail"),
    MailSourceProfile("apple_mail", "Apple Mail", "macOS Mail / Mail.app data"),
    MailSourceProfile("yahoo", "Yahoo Mail Export", "Yahoo mail export archive"),
    MailSourceProfile("aol", "AOL Mail Export", "AOL mail export archive"),
    MailSourceProfile("proton", "Proton Mail Export", "Proton Mail supported export"),
    MailSourceProfile("outlook_pst", "Outlook PST", "Microsoft Outlook PST (future-ready)"),
    MailSourceProfile("outlook_ost", "Outlook OST", "Microsoft Outlook OST (future-ready)"),
)


def supported_import_labels() -> tuple[str, ...]:
    return (
        "MBOX",
        "EML",
        "MSG",
        "Maildir",
        "Thunderbird Profiles",
        "Apple Mail",
        "Gmail Takeout Mail",
        "Outlook PST (future-ready)",
        "Outlook OST (future-ready)",
        "AOL Mail exports",
        "Yahoo Mail exports",
        "Proton Mail exports",
        "Generic RFC822 email",
        "ZIP containing mail evidence",
    )


def detect_source_profile(path: Path) -> Optional[MailSourceProfile]:
    text = str(path).replace("\\", "/").lower()
    name = path.name.lower()
    if path.suffix.lower() in {".pst"}:
        return next(p for p in _PROFILES if p.key == "outlook_pst")
    if path.suffix.lower() in {".ost"}:
        return next(p for p in _PROFILES if p.key == "outlook_ost")
    if "takeout" in text and ("mail" in text or name.endswith(".mbox") or name.endswith(".zip")):
        return next(p for p in _PROFILES if p.key == "gmail_takeout")
    if "thunderbird" in text or "/mail/local folders" in text or name.endswith(".msf"):
        return next(p for p in _PROFILES if p.key == "thunderbird")
    if "/library/mail/" in text or ".emlx" in text or "mail data" in text or "/mail.app/" in text:
        return next(p for p in _PROFILES if p.key == "apple_mail")
    if "yahoo" in text and ("mail" in text or name.endswith(".mbox") or name.endswith(".zip")):
        return next(p for p in _PROFILES if p.key == "yahoo")
    if "aol" in text and ("mail" in text or name.endswith(".mbox") or name.endswith(".zip")):
        return next(p for p in _PROFILES if p.key == "aol")
    if "proton" in text and ("mail" in text or name.endswith(".mbox") or name.endswith(".zip")):
        return next(p for p in _PROFILES if p.key == "proton")
    return None
