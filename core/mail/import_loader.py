"""Discover and parse mail evidence from files, folders, and archives."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Callable, Iterator, List, Optional, Tuple

from core.mail.detector import detect_mail_format
from core.mail.folder_inference import infer_folder_from_path
from core.mail.models import MailMessageRecord
from core.mail.parsers.maildir_parser import iter_maildir_messages
from core.mail.parsers.mbox_parser import estimate_mbox_message_count, iter_mbox_messages
from core.mail.parsers.msg_parser import parse_msg_file
from core.mail.parsers.rfc822_parser import parse_eml_file, parse_rfc822_bytes

ProgressCallback = Optional[Callable[[int, str], None]]
CancelCallback = Optional[Callable[[], bool]]

_MAIL_FILE_SUFFIXES = {".eml", ".msg", ".mail", ".mhtml", ".mht", ".emlx"}


def _emit(progress: ProgressCallback, percent: int, detail: str) -> None:
    if progress:
        progress(percent, detail)


def _parse_single_file(
    path: Path,
    staging: Path,
    folder: Optional[str] = None,
    *,
    progress: ProgressCallback = None,
    should_cancel: CancelCallback = None,
) -> Iterator[MailMessageRecord]:
    resolved_folder = folder or infer_folder_from_path(path)
    fmt = detect_mail_format(path)
    if fmt == "mbox":
        yield from iter_mbox_messages(
            path,
            staging,
            folder=resolved_folder,
            progress=progress,
            should_cancel=should_cancel,
            estimated_total=estimate_mbox_message_count(path),
        )
        return
    if fmt == "msg":
        yield parse_msg_file(path, staging, folder=resolved_folder)
        return
    if fmt in {"eml", "rfc822", "mhtml", "mht", "emlx"}:
        yield parse_eml_file(path, staging, folder=resolved_folder)
        return
    if fmt == "maildir" and path.is_dir():
        yield from iter_maildir_messages(path, staging, should_cancel=should_cancel)
        return
    try:
        data = path.read_bytes()
        if b"Message-ID:" in data[:4096] or b"From:" in data[:4096] or b"Received:" in data[:4096]:
            yield parse_rfc822_bytes(
                data,
                source_path=str(path),
                source_format="rfc822",
                folder=resolved_folder,
                staging_dir=staging,
            )
    except OSError:
        return


def _collect_files(root: Path) -> List[Path]:
    files: List[Path] = []
    if root.is_file():
        return [root]
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix in _MAIL_FILE_SUFFIXES or suffix == ".mbox" or suffix == "":
            files.append(path)
    return files


def _extract_zip(source: Path, destination: Path) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source) as archive:
        archive.extractall(destination)
    return destination


def iter_messages_from_source(
    source: Path,
    staging: Path,
    *,
    progress: ProgressCallback = None,
    should_cancel: CancelCallback = None,
) -> Iterator[MailMessageRecord]:
    """Stream messages from ``source`` one at a time (memory-safe for large MBOX)."""
    source = Path(source)
    staging.mkdir(parents=True, exist_ok=True)

    fmt = detect_mail_format(source)
    if fmt in {"pst", "ost"}:
        return

    parse_root = source
    if source.is_file() and source.suffix.lower() == ".zip":
        _emit(progress, 2, "Extracting ZIP archive…")
        parse_root = _extract_zip(source, staging / "extracted")
        fmt = "zip"

    if fmt == "maildir" and source.is_dir():
        _emit(progress, 5, "Parsing Maildir…")
        yield from iter_maildir_messages(parse_root, staging, should_cancel=should_cancel)
        return

    if fmt == "mbox" and parse_root.is_file():
        _emit(progress, 3, f"Opening MBOX ({parse_root.name})…")
        yield from iter_mbox_messages(
            parse_root,
            staging,
            folder=infer_folder_from_path(parse_root),
            progress=progress,
            should_cancel=should_cancel,
            estimated_total=estimate_mbox_message_count(parse_root),
            fast_bulk=True,
        )
        return

    candidates = _collect_files(parse_root)
    if not candidates:
        return

    total = len(candidates)
    for index, path in enumerate(candidates):
        if should_cancel and should_cancel():
            break
        _emit(progress, 5 + int(80 * index / max(1, total)), f"Parsing {path.name}")
        try:
            yield from _parse_single_file(
                path,
                staging,
                progress=progress,
                should_cancel=should_cancel,
            )
        except RuntimeError:
            continue
        except Exception:
            continue


def load_messages_from_source(
    source: Path,
    staging: Path,
    *,
    progress: ProgressCallback = None,
    should_cancel: CancelCallback = None,
) -> Tuple[List[MailMessageRecord], str, List[str]]:
    """Parse all messages reachable from ``source``. Returns (messages, format, warnings)."""
    warnings: List[str] = []
    source = Path(source)
    fmt = detect_mail_format(source)
    if fmt in {"pst", "ost"}:
        return [], fmt, [f"{fmt.upper()} support is planned — export to EML/MBOX/MSG and import those files."]

    messages = list(
        iter_messages_from_source(
            source,
            staging,
            progress=progress,
            should_cancel=should_cancel,
        )
    )
    if not messages:
        return [], fmt if fmt != "unknown" else "folder", warnings or [
            "No supported mail files were found in the selected source."
            if fmt == "unknown"
            else "No messages could be parsed from the selected source."
        ]

    resolved_format = fmt if fmt != "unknown" else "folder"
    return messages, resolved_format, warnings
