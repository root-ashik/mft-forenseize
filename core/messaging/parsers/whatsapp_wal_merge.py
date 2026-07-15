"""Merge WhatsApp SQLite WAL sidecars into a readable database snapshot."""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Callable, Optional, Tuple


def companion_wal_path(db_path: Path) -> Optional[Path]:
    """Return a non-empty WAL file adjacent to ``db_path`` if present."""
    candidates = (
        db_path.with_name(f"{db_path.name}-wal"),
        db_path.parent / f"{db_path.name}-wal",
        db_path.with_suffix(f"{db_path.suffix}-wal"),
    )
    for candidate in candidates:
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate
    return None


def companion_shm_path(db_path: Path) -> Optional[Path]:
    candidates = (
        db_path.with_name(f"{db_path.name}-shm"),
        db_path.parent / f"{db_path.name}-shm",
        db_path.with_suffix(f"{db_path.suffix}-shm"),
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def prepare_wal_merged_database(db_path: str | Path) -> Tuple[Path, Callable[[], None]]:
    """Return a database path with WAL applied and a cleanup callback.

    When no WAL exists, returns the original path and a no-op cleanup.
    """
    source = Path(db_path)
    wal_path = companion_wal_path(source)
    if wal_path is None:
        return source, lambda: None

    temp_dir = Path(tempfile.mkdtemp(prefix="mft-wa-wal-"))
    merged_db = temp_dir / source.name
    shutil.copy2(source, merged_db)
    shutil.copy2(wal_path, merged_db.with_name(f"{merged_db.name}-wal"))
    shm_path = companion_shm_path(source)
    if shm_path is not None:
        shutil.copy2(shm_path, merged_db.with_name(f"{merged_db.name}-shm"))

    conn = sqlite3.connect(merged_db)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
    finally:
        conn.close()

    def cleanup() -> None:
        shutil.rmtree(temp_dir, ignore_errors=True)

    return merged_db, cleanup
