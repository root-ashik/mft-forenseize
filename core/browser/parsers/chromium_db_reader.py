"""Read-only access to an acquired Chromium browser database copy."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from core.browser.errors import ParserValidationResult
from core.browser.parsers.chromium_schema import (
    AUTOFILL_TABLE_ALIASES,
    BOOKMARK_TABLE_ALIASES,
    CACHE_TABLE_ALIASES,
    COOKIE_TABLE_ALIASES,
    DOWNLOAD_TABLE_ALIASES,
    EXTENSION_TABLE_ALIASES,
    FAVICON_TABLE_ALIASES,
    SEARCH_TABLE_ALIASES,
    SESSION_TABLE_ALIASES,
    TAB_TABLE_ALIASES,
    URL_TABLE_ALIASES,
    VISIT_TABLE_ALIASES,
)

SQLITE_HEADER = b"SQLite format 3\x00"
REQUIRED_TABLES = ("urls", "visits")
OPTIONAL_TABLES = (
    "downloads",
    "bookmarks",
    "keyword_search_terms",
    "cookies",
    "sessions",
    "autofill",
    "extensions",
    "tabs",
    "favicons",
    "cache_index",
)


def normalize_timestamp(value: Optional[int]) -> str:
    if value in (None, 0):
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    try:
        if value > 10_000_000_000_000_000:
            seconds = value / 1_000_000 - 11644473600
        elif value > 10_000_000_000_000:
            seconds = value / 1_000_000
        elif value > 10_000_000_000:
            seconds = value / 1_000
        else:
            seconds = float(value)
        return datetime.fromtimestamp(seconds, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _pick_table(conn: sqlite3.Connection, aliases: Tuple[str, ...]) -> Optional[str]:
    existing = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    for alias in aliases:
        if alias in existing:
            return alias
    return None


def _table_columns(conn: sqlite3.Connection, table: str) -> Set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def validate_top_sites_database(path: str | Path) -> ParserValidationResult:
    db_path = Path(path)
    if not db_path.exists():
        return ParserValidationResult.fail(f"Database file not found: {db_path}")
    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        return ParserValidationResult.fail(f"Cannot open database: {exc}")
    try:
        existing = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if not any(alias in existing for alias in ("top_sites", "thumbnails")):
            return ParserValidationResult.fail("Missing top_sites table")
        return ParserValidationResult.ok()
    except sqlite3.Error as exc:
        return ParserValidationResult.fail(f"Database validation failed: {exc}")
    finally:
        conn.close()


def validate_preferences_file(path: str | Path) -> ParserValidationResult:
    pref_path = Path(path)
    if not pref_path.exists():
        return ParserValidationResult.fail(f"Preferences file not found: {pref_path}")
    try:
        text = pref_path.read_text(encoding="utf-8", errors="ignore")
        if not text.strip():
            return ParserValidationResult.fail("Preferences file is empty")
        return ParserValidationResult.ok()
    except OSError as exc:
        return ParserValidationResult.fail(f"Cannot read preferences: {exc}")


def validate_chromium_database(path: str | Path) -> ParserValidationResult:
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
class ChromiumHistoryRow:
    url_id: int
    url: str
    title: Optional[str]
    visit_count: int
    typed_count: int
    last_visit_time: Optional[int]


@dataclass
class ChromiumVisitRow:
    visit_id: int
    url_id: int
    visit_time: Optional[int]
    from_visit: Optional[int] = None
    transition: Optional[int] = None
    visit_duration: Optional[int] = None


@dataclass
class ChromiumTopSiteRow:
    site_id: int
    url: str
    title: Optional[str]
    url_rank: Optional[int]
    last_updated: Optional[int]


@dataclass
class ChromiumDownloadRow:
    download_id: int
    url: Optional[str]
    target_path: Optional[str]
    start_time: Optional[int]
    received_bytes: Optional[int]
    total_bytes: Optional[int]
    state: Optional[int]


class ChromiumDatabaseReader:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.warnings: List[str] = []
        self._conn: Optional[sqlite3.Connection] = None

    def __enter__(self) -> "ChromiumDatabaseReader":
        self._conn = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True)
        self._conn.row_factory = sqlite3.Row
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    def iter_history(self) -> Iterator[ChromiumHistoryRow]:
        assert self._conn
        table = _pick_table(self._conn, URL_TABLE_ALIASES)
        if not table:
            return
        for row in self._conn.execute(f"SELECT * FROM {table}").fetchall():
            try:
                yield ChromiumHistoryRow(
                    url_id=int(row["id"]),
                    url=str(row["url"]),
                    title=row["title"],
                    visit_count=int(row["visit_count"] or 0),
                    typed_count=int(row["typed_count"] or 0),
                    last_visit_time=int(row["last_visit_time"]) if row["last_visit_time"] is not None else None,
                )
            except Exception as exc:
                self.warnings.append(f"Failed to read history row: {exc}")

    def iter_visits(self) -> Iterator[ChromiumVisitRow]:
        assert self._conn
        table = _pick_table(self._conn, VISIT_TABLE_ALIASES)
        if not table:
            return
        columns = _table_columns(self._conn, table)
        for row in self._conn.execute(f"SELECT * FROM {table}").fetchall():
            try:
                yield ChromiumVisitRow(
                    visit_id=int(row["id"]),
                    url_id=int(row["url"]),
                    visit_time=int(row["visit_time"]) if row["visit_time"] is not None else None,
                    from_visit=int(row["from_visit"]) if "from_visit" in columns and row["from_visit"] is not None else None,
                    transition=int(row["transition"]) if "transition" in columns and row["transition"] is not None else None,
                    visit_duration=int(row["visit_duration"]) if "visit_duration" in columns and row["visit_duration"] is not None else None,
                )
            except Exception as exc:
                self.warnings.append(f"Failed to read visit row: {exc}")

    def build_redirect_chains(self) -> Dict[int, List[str]]:
        chains: Dict[int, List[str]] = {}
        visit_urls: Dict[int, str] = {}
        for visit in self.iter_visits():
            url = self.lookup_url(visit.url_id)
            if url:
                visit_urls[visit.visit_id] = url
        for visit in self.iter_visits():
            if visit.from_visit and visit.from_visit in visit_urls:
                chain = chains.get(visit.from_visit, [visit_urls[visit.from_visit]])
                if url := visit_urls.get(visit.visit_id):
                    chain = chain + [url]
                chains[visit.visit_id] = chain
        return chains

    def iter_downloads(self) -> Iterator[ChromiumDownloadRow]:
        assert self._conn
        table = _pick_table(self._conn, DOWNLOAD_TABLE_ALIASES)
        if not table:
            return
        columns = _table_columns(self._conn, table)
        for row in self._conn.execute(f"SELECT * FROM {table}").fetchall():
            try:
                yield ChromiumDownloadRow(
                    download_id=int(row["id"]),
                    url=row["url"] if "url" in columns else row["tab_url"] if "tab_url" in columns else None,
                    target_path=row["target_path"] if "target_path" in columns else row["current_path"] if "current_path" in columns else None,
                    start_time=int(row["start_time"]) if "start_time" in columns and row["start_time"] is not None else None,
                    received_bytes=int(row["received_bytes"]) if "received_bytes" in columns and row["received_bytes"] is not None else None,
                    total_bytes=int(row["total_bytes"]) if "total_bytes" in columns and row["total_bytes"] is not None else None,
                    state=int(row["state"]) if "state" in columns and row["state"] is not None else None,
                )
            except Exception as exc:
                self.warnings.append(f"Failed to read download row: {exc}")

    def iter_simple_rows(self, aliases: Tuple[str, ...], mapping: Dict[str, str]) -> Iterator[Dict[str, Any]]:
        assert self._conn
        table = _pick_table(self._conn, aliases)
        if not table:
            return
        columns = _table_columns(self._conn, table)
        for row in self._conn.execute(f"SELECT * FROM {table}").fetchall():
            try:
                payload = {target: row[source] for target, source in mapping.items() if source in columns}
                payload["_id"] = row["id"] if "id" in columns else row[0]
                yield payload
            except Exception as exc:
                self.warnings.append(f"Failed to read {table} row: {exc}")

    def iter_bookmarks(self) -> Iterator[Dict[str, Any]]:
        yield from self.iter_simple_rows(
            BOOKMARK_TABLE_ALIASES,
            {
                "url": "url",
                "title": "title",
                "folder": "folder",
                "date_added": "date_added",
                "parent_id": "parent",
                "modified": "date_modified",
                "deleted": "is_deleted",
            },
        )

    def iter_search_terms(self) -> Iterator[Dict[str, Any]]:
        assert self._conn
        table = _pick_table(self._conn, SEARCH_TABLE_ALIASES)
        if not table:
            return
        columns = _table_columns(self._conn, table)
        for row in self._conn.execute(f"SELECT * FROM {table}").fetchall():
            try:
                term = row["term"] if "term" in columns else row["lower_term"] if "lower_term" in columns else None
                yield {
                    "_id": row["keyword_id"] if "keyword_id" in columns else row["id"],
                    "term": term,
                    "url_id": row["url_id"] if "url_id" in columns else None,
                }
            except Exception as exc:
                self.warnings.append(f"Failed to read search term row: {exc}")

    def iter_cookies(self) -> Iterator[Dict[str, Any]]:
        yield from self.iter_simple_rows(
            COOKIE_TABLE_ALIASES,
            {
                "host": "host_key",
                "name": "name",
                "path": "path",
                "created_time": "creation_utc",
                "expires_time": "expires_utc",
                "secure": "is_secure",
                "http_only": "is_httponly",
            },
        )

    def iter_sessions(self) -> Iterator[Dict[str, Any]]:
        yield from self.iter_simple_rows(
            SESSION_TABLE_ALIASES,
            {"session_type": "session_type", "started_time": "start_time", "ended_time": "end_time", "tab_count": "tab_count"},
        )

    def iter_autofill(self) -> Iterator[Dict[str, Any]]:
        yield from self.iter_simple_rows(
            AUTOFILL_TABLE_ALIASES,
            {"field_name": "name", "created_time": "date_created", "last_used_time": "date_last_used", "use_count": "count"},
        )

    def iter_extensions(self) -> Iterator[Dict[str, Any]]:
        yield from self.iter_simple_rows(
            EXTENSION_TABLE_ALIASES,
            {"name": "name", "version": "version", "enabled": "enabled", "action": "action", "install_time": "install_time"},
        )

    def iter_tabs(self) -> Iterator[Dict[str, Any]]:
        yield from self.iter_simple_rows(
            TAB_TABLE_ALIASES,
            {"url": "url", "title": "title", "last_accessed": "last_accessed", "tab_state": "tab_state"},
        )

    def iter_favicons(self) -> Iterator[Dict[str, Any]]:
        yield from self.iter_simple_rows(FAVICON_TABLE_ALIASES, {"url": "page_url", "icon_url": "icon_url", "last_updated": "last_updated"})

    def iter_cache_index(self) -> Iterator[Dict[str, Any]]:
        yield from self.iter_simple_rows(CACHE_TABLE_ALIASES, {"url": "url", "cache_key": "cache_key", "last_updated": "last_updated"})

    def lookup_url(self, url_id: Optional[int]) -> Optional[str]:
        if url_id is None:
            return None
        assert self._conn
        table = _pick_table(self._conn, URL_TABLE_ALIASES)
        if not table:
            return None
        row = self._conn.execute(f"SELECT url FROM {table} WHERE id = ?", (url_id,)).fetchone()
        return None if row is None else str(row["url"])

    def lookup_url_title(self, url_id: Optional[int]) -> Tuple[Optional[str], Optional[str]]:
        if url_id is None:
            return None, None
        assert self._conn
        table = _pick_table(self._conn, URL_TABLE_ALIASES)
        if not table:
            return None, None
        row = self._conn.execute(f"SELECT url, title FROM {table} WHERE id = ?", (url_id,)).fetchone()
        if row is None:
            return None, None
        return str(row["url"]), row["title"]


class TopSitesDatabaseReader:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.warnings: List[str] = []

    def __enter__(self) -> "TopSitesDatabaseReader":
        self._conn = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True)
        self._conn.row_factory = sqlite3.Row
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    def iter_top_sites(self) -> Iterator[ChromiumTopSiteRow]:
        table = _pick_table(self._conn, ("top_sites", "thumbnails"))
        if not table:
            return
        columns = _table_columns(self._conn, table)
        for row in self._conn.execute(f"SELECT * FROM {table}").fetchall():
            try:
                yield ChromiumTopSiteRow(
                    site_id=int(row["id"]),
                    url=str(row["url"]),
                    title=row["title"] if "title" in columns else None,
                    url_rank=int(row["url_rank"]) if "url_rank" in columns and row["url_rank"] is not None else None,
                    last_updated=int(row["last_updated"]) if "last_updated" in columns and row["last_updated"] is not None else None,
                )
            except Exception as exc:
                self.warnings.append(f"Failed to read top site row: {exc}")
