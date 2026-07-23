"""Parse MBOX archives."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Iterator, List, Optional

from core.mail.mbox_extractor import iter_mbox_message_bytes
from core.mail.models import MailMessageRecord
from core.mail.parsers.rfc822_parser import parse_rfc822_bytes

CancelCallback = Optional[Callable[[], bool]]
ProgressCallback = Optional[Callable[[int, str], None]]


def estimate_mbox_message_count(path: Path) -> int:
    """Fast estimate of message count for progress display."""
    count = 0
    try:
        with path.open("rb") as handle:
            prefix = handle.read(5)
            if prefix.startswith(b"From "):
                count = 1
            while True:
                chunk = handle.read(1024 * 1024)
                if not chunk:
                    break
                count += chunk.count(b"\nFrom ")
    except OSError:
        return 1
    return max(count, 1)


def iter_mbox_messages(
    path: Path,
    staging_dir: Path,
    folder: str = "Inbox",
    *,
    progress: ProgressCallback = None,
    should_cancel: CancelCallback = None,
    estimated_total: Optional[int] = None,
    fast_bulk: bool = True,
) -> Iterator[MailMessageRecord]:
    total_hint = estimated_total or estimate_mbox_message_count(path)
    for index, data in iter_mbox_message_bytes(path, should_cancel=should_cancel):
        if should_cancel and should_cancel():
            break
        if progress and (index == 0 or (index + 1) % 10 == 0):
            percent = 5 + int(75 * (index + 1) / max(total_hint, index + 1))
            progress(
                min(80, percent),
                f"Parsing MBOX message {index + 1:,}"
                + (f" / ~{total_hint:,}" if total_hint > 1 else ""),
            )
        yield parse_rfc822_bytes(
            data,
            source_path=str(path),
            source_format="mbox",
            folder=folder,
            staging_dir=staging_dir,
            message_index=index,
            fast_bulk=fast_bulk,
        )


def parse_mbox_file(path: Path, staging_dir: Path, folder: str = "Inbox") -> List[MailMessageRecord]:
    return list(iter_mbox_messages(path, staging_dir, folder=folder, fast_bulk=False))
