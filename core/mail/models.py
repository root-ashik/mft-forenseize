"""Mail investigation models (forensic email viewer)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class MailAttachmentRecord:
    filename: str
    mime_type: str
    size: int
    sha256: str
    md5: str
    local_path: str
    evidence_id: Optional[int] = None
    content_id: Optional[str] = None
    is_inline: bool = False


@dataclass
class MailMessageRecord:
    message_key: str
    mailbox: str
    folder: str
    subject: str
    sender: str
    recipients_to: str
    recipients_cc: str
    recipients_bcc: str
    date_utc: str
    message_id: str
    in_reply_to: str
    references: str
    thread_key: str
    body_plain: str
    body_html: str
    headers_raw: str
    source_raw: str
    source_path: str
    source_format: str
    has_attachments: bool
    read_flag: bool
    size_bytes: int
    sha256: str
    md5: str
    evidence_id: Optional[int] = None
    attachments: List[MailAttachmentRecord] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class MailImportResult:
    format: str
    messages_indexed: int
    attachments_indexed: int
    evidence_registered: int
    warnings: List[str] = field(default_factory=list)
    source_profile: Optional[str] = None
    timeline_events: int = 0
    import_key: Optional[str] = None
