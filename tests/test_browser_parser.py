"""Phase 7.1: Browser parser validation, parsing, search, and timeline tests."""

from __future__ import annotations

import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from core.browser.bootstrap import create_browser_engine
from core.browser.parser_base import ParserContext
from core.browser.parsers.chrome_parser import ChromeParser
from core.browser.parsers.firefox_parser import FirefoxParser
from core.browser.search_engine import UnifiedBrowserSearchEngine
from database.repositories.browser_artifact_repository import BrowserArtifactRepository
from database.repositories.timeline_repository import TimelineRepository


def _create_chromium_history_db(path: Path, *, history_count: int = 0) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, title TEXT, visit_count INTEGER, typed_count INTEGER, last_visit_time INTEGER);
        CREATE TABLE visits (id INTEGER PRIMARY KEY, url INTEGER, visit_time INTEGER, from_visit INTEGER, transition INTEGER, visit_duration INTEGER);
        CREATE TABLE downloads (id INTEGER PRIMARY KEY, url TEXT, target_path TEXT, start_time INTEGER, received_bytes INTEGER, total_bytes INTEGER, state INTEGER);
        CREATE TABLE bookmarks (id INTEGER PRIMARY KEY, url TEXT, title TEXT, folder TEXT, date_added INTEGER);
        CREATE TABLE keyword_search_terms (keyword_id INTEGER PRIMARY KEY, url_id INTEGER, lower_term TEXT, term TEXT);
        CREATE TABLE cookies (id INTEGER PRIMARY KEY, host_key TEXT, name TEXT, path TEXT, creation_utc INTEGER, expires_utc INTEGER, is_secure INTEGER, is_httponly INTEGER);
        CREATE TABLE sessions (id INTEGER PRIMARY KEY, session_type TEXT, start_time INTEGER, end_time INTEGER, tab_count INTEGER);
        """
    )
    conn.execute(
        "INSERT INTO urls (id, url, title, visit_count, typed_count, last_visit_time) VALUES (1, 'https://example.com', 'Example', 3, 1, 1700000000)"
    )
    conn.execute("INSERT INTO visits (id, url, visit_time) VALUES (1, 1, 1700000000)")
    conn.execute(
        "INSERT INTO downloads (id, url, target_path, start_time, received_bytes, total_bytes, state) VALUES (1, 'https://example.com/file.zip', '/sdcard/Download/file.zip', 1700000100, 100, 100, 1)"
    )
    conn.execute(
        "INSERT INTO bookmarks (id, url, title, folder, date_added) VALUES (1, 'https://bookmark.example', 'Bookmark', 'Bar', 1700000200)"
    )
    conn.execute("INSERT INTO keyword_search_terms (keyword_id, url_id, term) VALUES (1, 1, 'forensics query')")
    conn.execute(
        "INSERT INTO cookies (id, host_key, name, path, creation_utc, expires_utc, is_secure, is_httponly) VALUES (1, '.example.com', 'sid', '/', 1700000300, 1700000400, 1, 1)"
    )
    conn.execute("INSERT INTO sessions (id, session_type, start_time, end_time, tab_count) VALUES (1, 'normal', 1700000500, 1700000600, 2)")
    next_id = 1000
    for i in range(history_count):
        conn.execute(
            "INSERT INTO urls (id, url, title, visit_count, typed_count, last_visit_time) VALUES (?, ?, ?, 1, 0, ?)",
            (next_id + i, f"https://bulk.example/{i}", f"Bulk {i}", 1700100000 + i),
        )
    conn.commit()
    conn.close()


def _create_firefox_places_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE moz_places (id INTEGER PRIMARY KEY, url TEXT, title TEXT, visit_count INTEGER, last_visit_date INTEGER);
        CREATE TABLE moz_historyvisits (id INTEGER PRIMARY KEY, place_id INTEGER, visit_date INTEGER);
        CREATE TABLE moz_bookmarks (id INTEGER PRIMARY KEY, title TEXT, dateAdded INTEGER);
        CREATE TABLE moz_downloads (id INTEGER PRIMARY KEY, source TEXT, target TEXT, startTime INTEGER, endTime INTEGER);
        CREATE TABLE moz_cookies (id INTEGER PRIMARY KEY, host TEXT, name TEXT, path TEXT, creationTime INTEGER);
        """
    )
    conn.execute(
        "INSERT INTO moz_places (id, url, title, visit_count, last_visit_date) VALUES (1, 'https://firefox.example', 'Firefox Site', 2, 1700000000000000)"
    )
    conn.execute("INSERT INTO moz_historyvisits (id, place_id, visit_date) VALUES (1, 1, 1700000000000000)")
    conn.execute("INSERT INTO moz_bookmarks (id, title, dateAdded) VALUES (1, 'Fx Bookmark', 1700000100000000)")
    conn.execute(
        "INSERT INTO moz_downloads (id, source, target, startTime, endTime) VALUES (1, 'https://firefox.example/a.bin', '/sdcard/a.bin', 1700000200000000, 1700000300000000)"
    )
    conn.execute("INSERT INTO moz_cookies (id, host, name, path, creationTime) VALUES (1, 'firefox.example', 'fx', '/', 1700000400000000)")
    conn.commit()
    conn.close()


class BrowserParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "browser.db")
        self.case_number = "CASE-BR-P"
        self.device_uid = "DEV-BR-P"
        self.evidence_root = Path(self._tmp.name) / "evidence"
        self.db_dir = self.evidence_root / "chrome_databases"
        self.db_dir.mkdir(parents=True)
        self.chrome_parser = ChromeParser()
        self.firefox_parser = FirefoxParser()
        self.engine = create_browser_engine(self.db_path)
        self.search = UnifiedBrowserSearchEngine(self.db_path)
        self.artifact_repository = BrowserArtifactRepository(self.db_path)
        self.timeline_repository = TimelineRepository(self.db_path)

    def _context(self) -> ParserContext:
        return ParserContext(case_number=self.case_number, device_uid=self.device_uid, evidence_root=str(self.evidence_root))

    def test_chrome_parser_validation_and_history(self) -> None:
        _create_chromium_history_db(self.db_dir / "History")
        source = self.chrome_parser.discover(self._context())[0]
        self.assertTrue(self.chrome_parser.validate(self._context(), source))
        result = self.engine.execute_parser("chrome", self._context(), publish_timeline=True)
        self.assertEqual(result["sources_processed"], 1)
        self.assertGreater(result["new_artifacts"], 0)
        self.assertGreater(result["timeline_events"], 0)
        self.assertGreater(self.artifact_repository.count_history(self.case_number, self.device_uid, "chrome"), 0)

    def test_chrome_downloads_bookmarks_cookies_and_dedup(self) -> None:
        _create_chromium_history_db(self.db_dir / "History")
        first = self.engine.execute_parser("chrome", self._context(), publish_timeline=True)
        second = self.engine.execute_parser("chrome", self._context(), publish_timeline=True)
        self.assertGreater(first["new_artifacts"], 0)
        self.assertEqual(second["new_artifacts"], 0)
        timeline = self.timeline_repository.filter(case_number=self.case_number, device_uid=self.device_uid, event_type="url_visited")
        self.assertGreaterEqual(len(timeline), 1)

    def test_unified_search_integration(self) -> None:
        _create_chromium_history_db(self.db_dir / "History")
        self.engine.execute_parser("chrome", self._context(), publish_timeline=True)
        page = self.search.search({"case_number": self.case_number, "keyword": "example.com", "app_key": "chrome"})
        self.assertGreater(page.total, 0)

    def test_corrupted_unsupported_and_large_history(self) -> None:
        corrupt = self.db_dir / "History"
        corrupt.write_bytes(b"bad")
        corrupt_source = self.chrome_parser.discover(self._context())[0]
        self.assertFalse(self.chrome_parser.validate(self._context(), corrupt_source))

        unsupported = self.db_dir / "Cookies"
        conn = sqlite3.connect(unsupported)
        conn.execute("CREATE TABLE unrelated (_id INTEGER PRIMARY KEY)")
        conn.commit()
        conn.close()
        cookie_source = next(s for s in self.chrome_parser.discover(self._context()) if s.path.endswith("Cookies"))
        self.assertFalse(self.chrome_parser.validate(self._context(), cookie_source))

        (self.db_dir / "History").unlink(missing_ok=True)
        _create_chromium_history_db(self.db_dir / "History", history_count=500)
        start = time.perf_counter()
        result = self.engine.execute_parser("chrome", self._context(), publish_timeline=False)
        self.assertLess(time.perf_counter() - start, 15.0)
        self.assertGreater(result["new_artifacts"], 500)

    def test_firefox_parser_validation_and_parsing(self) -> None:
        firefox_dir = self.evidence_root / "firefox_databases"
        firefox_dir.mkdir(parents=True)
        _create_firefox_places_db(firefox_dir / "places.sqlite")
        source = self.firefox_parser.discover(self._context())[0]
        self.assertTrue(self.firefox_parser.validate(self._context(), source))
        result = self.engine.execute_parser("firefox", self._context(), publish_timeline=True)
        self.assertGreater(result["new_artifacts"], 0)
        page = self.search.search({"case_number": self.case_number, "keyword": "firefox.example", "app_key": "firefox"})
        self.assertGreater(page.total, 0)


if __name__ == "__main__":
    unittest.main()
