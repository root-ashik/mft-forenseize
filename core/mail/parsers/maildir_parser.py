"""Parse Maildir folders."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Iterator, List, Optional

from core.mail.folder_inference import infer_folder_from_path
from core.mail.models import MailMessageRecord
from core.mail.parsers.rfc822_parser import parse_eml_file, parse_rfc822_bytes

CancelCallback = Optional[Callable[[], bool]]


def iter_maildir_messages(
    path: Path,
    staging_dir: Path,
    *,
    should_cancel: CancelCallback = None,
) -> Iterator[MailMessageRecord]:
    for sub in ("cur", "new", "tmp"):
        subdir = path / sub
        if not subdir.is_dir():
            continue
        for item in sorted(subdir.iterdir()):
            if should_cancel and should_cancel():
                return
            if not item.is_file():
                continue
            folder = infer_folder_from_path(item, default="Inbox" if sub == "cur" else sub.capitalize())
            try:
                data = item.read_bytes()
                yield parse_rfc822_bytes(
                    data,
                    source_path=str(item),
                    source_format="maildir",
                    folder=folder,
                    staging_dir=staging_dir,
                    message_index=0,
                )
            except OSError:
                continue


def parse_maildir(path: Path, staging_dir: Path) -> List[MailMessageRecord]:
    if path.is_file():
        return [parse_eml_file(path, staging_dir)]
    return list(iter_maildir_messages(path, staging_dir))
