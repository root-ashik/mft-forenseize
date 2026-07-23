"""On-demand extraction of messages and attachments from MBOX archives."""

from __future__ import annotations

import email
from email import policy
from pathlib import Path
from typing import Callable, Iterator, List, Optional, Tuple

from core.mail.models import MailAttachmentRecord
from core.mail.path_utils import sanitize_filename


def iter_mbox_message_bytes(
    path: Path,
    *,
    should_cancel: Optional[Callable[[], bool]] = None,
) -> Iterator[Tuple[int, bytes]]:
    """Stream raw RFC822 bytes from an MBOX file (faster than ``mailbox.mbox``)."""
    index = 0
    current: List[bytes] = []
    line_count = 0
    with path.open("rb") as handle:
        for line in handle:
            line_count += 1
            if should_cancel and line_count % 4096 == 0 and should_cancel():
                return
            if line.startswith(b"From ") and current:
                yield index, b"".join(current)
                index += 1
                current = [line]
            else:
                current.append(line)
        if current:
            yield index, b"".join(current)


def read_mbox_message_bytes(path: Path, message_index: int) -> Optional[bytes]:
    for index, data in iter_mbox_message_bytes(path):
        if index == message_index:
            return data
    return None


def extract_attachments_to_staging(
    data: bytes,
    staging_dir: Path,
    message_key: str,
) -> List[MailAttachmentRecord]:
    """Extract attachment payloads from raw message bytes."""
    from core.mail.parsers.rfc822_parser import _decode_header, _hash_bytes

    msg = email.message_from_bytes(data, policy=policy.default)
    records: List[MailAttachmentRecord] = []
    staging_dir.mkdir(parents=True, exist_ok=True)
    attachment_index = 0
    for part in msg.walk():
        disposition = (part.get_content_disposition() or "").lower()
        filename = part.get_filename()
        ctype = (part.get_content_type() or "").lower()
        if disposition not in {"attachment", "inline"} and not filename:
            continue
        if disposition != "attachment" and ctype in {"text/plain", "text/html"} and not filename:
            continue
        filename = _decode_header(filename) or f"attachment_{attachment_index}"
        try:
            payload = part.get_payload(decode=True) or b""
        except Exception:
            payload = b""
        if not payload:
            continue
        safe_name = sanitize_filename(filename, fallback=f"attachment_{attachment_index}")
        file_key = sanitize_filename(message_key, fallback=f"message_{attachment_index}")
        dest = staging_dir / f"{file_key}_{attachment_index}_{safe_name}"
        dest.write_bytes(payload)
        sha256, md5 = _hash_bytes(payload)
        records.append(
            MailAttachmentRecord(
                filename=filename,
                mime_type=part.get_content_type() or "application/octet-stream",
                size=len(payload),
                sha256=sha256,
                md5=md5,
                local_path=str(dest),
                content_id=part.get("Content-ID"),
                is_inline=disposition == "inline",
            )
        )
        attachment_index += 1
    return records
