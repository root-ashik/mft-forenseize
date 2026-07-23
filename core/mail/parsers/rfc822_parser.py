"""Parse single RFC822 / EML messages."""

from __future__ import annotations

import email
import hashlib
from email import policy
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import List, Optional, Tuple

from core.mail.folder_inference import resolve_folder
from core.mail.models import MailAttachmentRecord, MailMessageRecord
from core.mail.path_utils import sanitize_filename

_BODY_STORE_LIMIT = 32_768


def _priority_from_headers(msg: email.message.Message) -> int:
    raw = _decode_header(msg.get("X-Priority") or msg.get("Importance") or "")
    if not raw:
        return 0
    digits = "".join(ch for ch in raw if ch.isdigit())
    if digits:
        return max(0, min(5, int(digits[0])))
    lowered = raw.lower()
    if "high" in lowered:
        return 1
    if "low" in lowered:
        return 5
    return 3


def _hash_bytes(data: bytes) -> Tuple[str, str]:
    return hashlib.sha256(data).hexdigest(), hashlib.md5(data).hexdigest()


def _strip_mbox_envelope(data: bytes) -> bytes:
    first_line = data.split(b"\n", 1)[0]
    if data.startswith(b"From ") and b"@xxx" in first_line:
        return data.split(b"\n", 1)[1]
    return data


def _split_headers_raw(data: bytes) -> str:
    for separator in (b"\r\n\r\n", b"\n\n"):
        if separator in data:
            return data.split(separator, 1)[0].decode("utf-8", errors="replace")
    return data.decode("utf-8", errors="replace")


def _decode_header(value: Optional[str]) -> str:
    if not value:
        return ""
    try:
        parts = email.header.decode_header(value)
        chunks: List[str] = []
        for text, charset in parts:
            if isinstance(text, bytes):
                chunks.append(text.decode(charset or "utf-8", errors="replace"))
            else:
                chunks.append(str(text))
        return " ".join(chunks).strip()
    except Exception:
        return str(value)


def _extract_bodies(msg: email.message.Message) -> Tuple[str, str]:
    plain = ""
    html = ""
    if msg.is_multipart():
        for part in msg.walk():
            ctype = (part.get_content_type() or "").lower()
            disposition = (part.get_content_disposition() or "").lower()
            if disposition == "attachment":
                continue
            if ctype not in {"text/plain", "text/html"}:
                continue
            try:
                payload = part.get_content()
            except Exception:
                payload = part.get_payload(decode=True)
            if isinstance(payload, bytes):
                text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
            else:
                text = str(payload or "")
            if ctype == "text/plain" and not plain:
                plain = text
            elif ctype == "text/html" and not html:
                html = text
    else:
        try:
            payload = msg.get_content()
        except Exception:
            payload = msg.get_payload(decode=True)
        if isinstance(payload, bytes):
            text = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
        else:
            text = str(payload or "")
        if (msg.get_content_type() or "").lower() == "text/html":
            html = text
        else:
            plain = text
    return plain.strip(), html.strip()


def _extract_attachments(
    msg: email.message.Message,
    staging: Path,
    message_key: str,
    *,
    write_files: bool = True,
) -> List[MailAttachmentRecord]:
    records: List[MailAttachmentRecord] = []
    if write_files:
        staging.mkdir(parents=True, exist_ok=True)
    index = 0
    for part in msg.walk():
        disposition = (part.get_content_disposition() or "").lower()
        filename = part.get_filename()
        ctype = (part.get_content_type() or "").lower()
        if disposition not in {"attachment", "inline"} and not filename:
            continue
        if disposition != "attachment" and ctype in {"text/plain", "text/html"} and not filename:
            continue
        filename = _decode_header(filename) or f"attachment_{index}"
        if not write_files:
            records.append(
                MailAttachmentRecord(
                    filename=filename,
                    mime_type=part.get_content_type() or "application/octet-stream",
                    size=0,
                    sha256="",
                    md5="",
                    local_path="",
                    content_id=part.get("Content-ID"),
                    is_inline=disposition == "inline",
                )
            )
            index += 1
            continue
        try:
            data = part.get_payload(decode=True) or b""
        except Exception:
            data = b""
        if not data:
            continue
        safe_name = sanitize_filename(filename, fallback=f"attachment_{index}")
        file_key = sanitize_filename(message_key, fallback=f"message_{index}")
        dest = staging / f"{file_key}_{index}_{safe_name}"
        dest.write_bytes(data)
        sha256, md5 = _hash_bytes(data)
        records.append(
            MailAttachmentRecord(
                filename=filename,
                mime_type=part.get_content_type() or "application/octet-stream",
                size=len(data),
                sha256=sha256,
                md5=md5,
                local_path=str(dest),
                content_id=part.get("Content-ID"),
                is_inline=disposition == "inline",
            )
        )
        index += 1
    return records


def _truncate_text(value: str, limit: int = _BODY_STORE_LIMIT) -> str:
    if len(value) <= limit:
        return value
    return value[:limit]


def parse_rfc822_bytes(
    data: bytes,
    *,
    source_path: str,
    source_format: str,
    folder: str = "Inbox",
    mailbox: str = "Imported",
    staging_dir: Path,
    message_index: int = 0,
    fast_bulk: bool = False,
) -> MailMessageRecord:
    data = _strip_mbox_envelope(data)
    msg = email.message_from_bytes(data, policy=policy.default)
    sha256, md5 = _hash_bytes(data)
    message_id = _decode_header(msg.get("Message-ID")) or f"generated-{sha256[:16]}"
    message_key = f"{source_format}:{Path(source_path).name}:{message_index}:{sha256[:12]}"
    in_reply_to = _decode_header(msg.get("In-Reply-To"))
    references = _decode_header(msg.get("References"))
    thread_key = in_reply_to or message_id or message_key
    date_utc = ""
    try:
        if msg.get("Date"):
            date_utc = parsedate_to_datetime(msg.get("Date")).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        date_utc = _decode_header(msg.get("Date"))
    plain, html = _extract_bodies(msg)
    if fast_bulk:
        header_sample = data[:16384].lower()
        has_attachments = (
            msg.get_content_maintype() == "multipart"
            and (b"content-disposition: attachment" in header_sample or b"filename=" in header_sample)
        )
        attachments: List[MailAttachmentRecord] = []
    else:
        attachments = _extract_attachments(
            msg,
            staging_dir / "attachments",
            message_key,
            write_files=True,
        )
        has_attachments = bool(attachments)
    headers_raw = _split_headers_raw(data)
    folder_name = folder
    folder_name = resolve_folder(
        Path(source_path),
        headers_raw=headers_raw,
        subject=_decode_header(msg.get("Subject")),
        sender=_decode_header(msg.get("From")),
    ) if folder_name == "Inbox" else folder_name

    exported_path = Path(source_path)
    if not fast_bulk:
        messages_dir = staging_dir / "messages"
        messages_dir.mkdir(parents=True, exist_ok=True)
        exported_path = messages_dir / f"{sanitize_filename(message_key)}.eml"
        if not exported_path.exists():
            exported_path.write_bytes(data)

    metadata = {"priority": _priority_from_headers(msg)}
    if fast_bulk and source_format == "mbox":
        metadata["mbox_index"] = message_index
        metadata["mbox_path"] = source_path
        metadata["attachments_deferred"] = bool(has_attachments)

    return MailMessageRecord(
        message_key=message_key,
        mailbox=mailbox,
        folder=folder_name,
        subject=_decode_header(msg.get("Subject")) or "(No Subject)",
        sender=_decode_header(msg.get("From")),
        recipients_to=_decode_header(msg.get("To")),
        recipients_cc=_decode_header(msg.get("Cc")),
        recipients_bcc=_decode_header(msg.get("Bcc")),
        date_utc=date_utc,
        message_id=message_id,
        in_reply_to=in_reply_to,
        references=references,
        thread_key=thread_key,
        body_plain=_truncate_text(plain),
        body_html=_truncate_text(html),
        headers_raw=headers_raw,
        source_raw="" if fast_bulk else data.decode("utf-8", errors="replace"),
        source_path=str(exported_path),
        source_format=source_format,
        has_attachments=has_attachments if fast_bulk else bool(attachments),
        read_flag=False,
        size_bytes=len(data),
        sha256=sha256,
        md5=md5,
        attachments=attachments,
        metadata=metadata,
    )


def parse_eml_file(path: Path, staging_dir: Path, folder: str = "Inbox") -> MailMessageRecord:
    data = path.read_bytes()
    return parse_rfc822_bytes(
        data,
        source_path=str(path),
        source_format="eml",
        folder=folder,
        staging_dir=staging_dir,
    )
