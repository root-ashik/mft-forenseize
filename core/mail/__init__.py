"""Forensic mail investigation module."""

from core.mail.engine import MailInvestigationEngine
from core.mail.models import MailAttachmentRecord, MailImportResult, MailMessageRecord

__all__ = [
    "MailInvestigationEngine",
    "MailAttachmentRecord",
    "MailImportResult",
    "MailMessageRecord",
]
