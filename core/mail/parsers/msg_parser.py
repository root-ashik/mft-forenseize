"""Parse Microsoft Outlook .msg files."""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

from core.mail.models import MailAttachmentRecord, MailMessageRecord
from core.mail.path_utils import sanitize_filename


def _hash_bytes(data: bytes) -> Tuple[str, str]:
    return hashlib.sha256(data).hexdigest(), hashlib.md5(data).hexdigest()


def _format_msg_date(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return str(value)


def _decode_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value).strip()


def parse_msg_file(path: Path, staging_dir: Path, folder: str = "Inbox") -> MailMessageRecord:
    """Parse a single Outlook MSG file into a forensic mail record."""
    try:
        import extract_msg  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "Outlook MSG support requires the extract-msg package. Install with: pip install extract-msg"
        ) from exc

    data = path.read_bytes()
    sha256, md5 = _hash_bytes(data)
    message_key = f"msg:{path.name}:{sha256[:12]}"

    msg = extract_msg.Message(str(path))
    try:
        subject = _decode_text(msg.subject) or "(No Subject)"
        sender = _decode_text(msg.sender)
        recipients_to = _decode_text(msg.to)
        recipients_cc = _decode_text(msg.cc)
        recipients_bcc = _decode_text(msg.bcc)
        date_utc = _format_msg_date(msg.date)
        message_id = _decode_text(getattr(msg, "messageId", None) or getattr(msg, "message_id", None))
        body_plain = _decode_text(msg.body)
        body_html = _decode_text(getattr(msg, "htmlBody", None) or getattr(msg, "html_body", None))

        headers = [
            f"Subject: {subject}",
            f"From: {sender}",
            f"To: {recipients_to}",
        ]
        if recipients_cc:
            headers.append(f"Cc: {recipients_cc}")
        if date_utc:
            headers.append(f"Date: {date_utc}")
        if message_id:
            headers.append(f"Message-ID: {message_id}")
        headers_raw = "\r\n".join(headers)

        attachments: List[MailAttachmentRecord] = []
        staging = staging_dir / "attachments"
        staging.mkdir(parents=True, exist_ok=True)
        for index, attachment in enumerate(getattr(msg, "attachments", []) or []):
            filename = _decode_text(getattr(attachment, "longFilename", None) or getattr(attachment, "shortFilename", None))
            filename = filename or f"attachment_{index}"
            payload = getattr(attachment, "data", None) or b""
            if not payload:
                continue
            safe_name = sanitize_filename(filename, fallback=f"attachment_{index}")
            file_key = sanitize_filename(message_key, fallback=f"message_{index}")
            dest = staging / f"{file_key}_{index}_{safe_name}"
            dest.write_bytes(payload)
            att_sha256, att_md5 = _hash_bytes(payload)
            attachments.append(
                MailAttachmentRecord(
                    filename=filename,
                    mime_type=_decode_text(getattr(attachment, "mimetype", None)) or "application/octet-stream",
                    size=len(payload),
                    sha256=att_sha256,
                    md5=att_md5,
                    local_path=str(dest),
                    is_inline=False,
                )
            )

        messages_dir = staging_dir / "messages"
        messages_dir.mkdir(parents=True, exist_ok=True)
        exported = messages_dir / f"{sanitize_filename(message_key)}.msg"
        if not exported.exists():
            exported.write_bytes(data)

        return MailMessageRecord(
            message_key=message_key,
            mailbox="Imported",
            folder=folder,
            subject=subject,
            sender=sender,
            recipients_to=recipients_to,
            recipients_cc=recipients_cc,
            recipients_bcc=recipients_bcc,
            date_utc=date_utc,
            message_id=message_id or f"generated-{sha256[:16]}",
            in_reply_to="",
            references="",
            thread_key=message_id or message_key,
            body_plain=body_plain,
            body_html=body_html,
            headers_raw=headers_raw,
            source_raw=headers_raw + "\r\n\r\n" + (body_plain or body_html),
            source_path=str(exported),
            source_format="msg",
            has_attachments=bool(attachments),
            read_flag=False,
            size_bytes=len(data),
            sha256=sha256,
            md5=md5,
            attachments=attachments,
            metadata={"original_path": str(path)},
        )
    finally:
        close = getattr(msg, "close", None)
        if callable(close):
            close()
