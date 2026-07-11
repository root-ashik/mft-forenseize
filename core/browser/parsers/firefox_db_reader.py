"""Mozilla Firefox database reader."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, List, Optional, Set, Tuple

from core.browser.errors import ParserValidationResult
from core.browser.parsers.chromium_db_reader import normalize_timestamp

REQUIRED_TABLES = ("moz_places", "moz_historyvisits")
OPTIONAL_TABLES = ("moz_bookmarks", "moz_downloads", "moz_cookies")


def validate_firefox_database(path: str | Path) -> ParserValidationResult:
    db_path = Path(path)
    if not db_path.exists():
        return ParserValidationResult.fail(f"Database file not found: {db_path}")
    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        return ParserValidationResult.fail(f"Cannot open database: {exc}")
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()
        if not integrity or integrity[0] != "ok":
            return ParserValidationResult.fail(f"Database integrity check failed: {integrity}")
        existing = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        missing = [table for table in REQUIRED_TABLES if table not in existing]
        if missing:
            return ParserValidationResult.fail(f"Missing required tables: {', '.join(missing)}")
        warnings = [f"Optional tables not present: {', '.join(t for t in OPTIONAL_TABLES if t not in existing)}"]
        return ParserValidationResult.ok(warnings=warnings)
    except sqlite3.Error as exc:
        return ParserValidationResult.fail(f"Database validation failed: {exc}")
    finally:
        conn.close()


@dataclass
class FirefoxPlaceRow:
    place_id: int
    url: str
    title: Optional[str]
    visit_count: int
    last_visit_date: Optional[int]


class FirefoxDatabaseReader:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.warnings: List[str] = []
        self._conn: Optional[sqlite3.Connection] = None

    def __enter__(self) -> "FirefoxDatabaseReader":
        self._conn = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True)
        self._conn.row_factory = sqlite3.Row
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    def iter_places(self) -> Iterator[FirefoxPlaceRow]:
        for row in self._conn.execute("SELECT * FROM moz_places").fetchall():
            try:
                yield FirefoxPlaceRow(
                    place_id=int(row["id"]),
                    url=str(row["url"]),
                    title=row["title"],
                    visit_count=int(row["visit_count"] or 0),
                    last_visit_date=int(row["last_visit_date"]) if row["last_visit_date"] is not None else None,
                )
            except Exception as exc:
                self.warnings.append(f"Failed to read place row: {exc}")

    def iter_bookmarks(self) -> Iterator[sqlite3.Row]:
        existing = {row[0] for row in self._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "moz_bookmarks" not in existing:
            return
        for row in self._conn.execute("SELECT * FROM moz_bookmarks").fetchall():
            yield row

    def iter_downloads(self) -> Iterator[sqlite3.Row]:
        existing = {row[0] for row in self._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "moz_downloads" not in existing:
            return
        for row in self._conn.execute("SELECT * FROM moz_downloads").fetchall():
            yield row

    def iter_cookies(self) -> Iterator[sqlite3.Row]:
        existing = {row[0] for row in self._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "moz_cookies" not in existing:
            return
        for row in self._conn.execute("SELECT * FROM moz_cookies").fetchall():
            yield row
