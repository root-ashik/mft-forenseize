"""Validate acquired binary artifacts are real files, not ADB error text."""

from __future__ import annotations

from pathlib import Path

_SQLITE_MAGIC = b"SQLite format 3\x00"
_ADB_ERROR_PREFIXES = (
    b"run-as:",
    b"adb:",
    b"error:",
    b"Permission denied",
    b"not debuggable",
    b"package ",
)


def is_sqlite_file(path: Path | str, *, min_size: int = 512) -> bool:
    """Return True when ``path`` looks like a readable SQLite database."""
    candidate = Path(path)
    if not candidate.is_file():
        return False
    try:
        size = candidate.stat().st_size
    except OSError:
        return False
    if size < min_size:
        return False
    try:
        header = candidate.read_bytes()[:16]
    except OSError:
        return False
    return header == _SQLITE_MAGIC


def is_adb_error_stub(path: Path | str) -> bool:
    """Detect small text files that are really failed ``run-as``/ADB output."""
    candidate = Path(path)
    if not candidate.is_file():
        return False
    try:
        size = candidate.stat().st_size
    except OSError:
        return False
    if size > 4096:
        return False
    try:
        sample = candidate.read_bytes()[:256]
    except OSError:
        return False
    if sample.startswith(_SQLITE_MAGIC):
        return False
    lowered = sample.lower()
    return any(prefix.lower() in lowered for prefix in _ADB_ERROR_PREFIXES)


def is_valid_acquired_binary(path: Path | str, *, expect_sqlite: bool = False) -> bool:
    """Reject obvious ADB failure stubs; optionally require SQLite magic bytes."""
    candidate = Path(path)
    if not candidate.is_file() or candidate.stat().st_size == 0:
        return False
    if is_adb_error_stub(candidate):
        return False
    if expect_sqlite:
        return is_sqlite_file(candidate)
    return True
