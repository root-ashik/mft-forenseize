"""Phase 7.2: Advanced browser artifacts, correlation, analytics, search, and timeline tests."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from core.browser.analytics import BrowserAnalytics
from core.browser.bootstrap import create_browser_engine
from core.browser.correlation import BrowserCorrelationEngine
from core.browser.parser_base import ParserContext
from core.browser.parsers.brave_parser import BraveParser
from core.browser.parsers.chrome_parser import ChromeParser
from core.browser.search_engine import UnifiedBrowserSearchEngine
from database.repositories.browser_artifact_repository import BrowserArtifactRepository
from database.repositories.timeline_repository import TimelineRepository


def _create_advanced_chromium_history_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE urls (
            id INTEGER PRIMARY KEY,
            url TEXT,
            title TEXT,
            visit_count INTEGER,
            typed_count INTEGER,
            last_visit_time INTEGER
        );
        CREATE TABLE visits (
            id INTEGER PRIMARY KEY,
            url INTEGER,
            visit_time INTEGER,
            from_visit INTEGER,
            transition INTEGER,
            visit_duration INTEGER
        );
        CREATE TABLE downloads (
            id INTEGER PRIMARY KEY,
            url TEXT,
            target_path TEXT,
            start_time INTEGER,
            received_bytes INTEGER,
            total_bytes INTEGER,
            state INTEGER
        );
        CREATE TABLE bookmarks (
            id INTEGER PRIMARY KEY,
            url TEXT,
            title TEXT,
            folder TEXT,
            date_added INTEGER,
            date_modified INTEGER,
            is_deleted INTEGER,
            parent INTEGER
        );
        CREATE TABLE keyword_search_terms (
            keyword_id INTEGER PRIMARY KEY,
            url_id INTEGER,
            lower_term TEXT,
            term TEXT
        );
        CREATE TABLE cookies (
            id INTEGER PRIMARY KEY,
            host_key TEXT,
            name TEXT,
            path TEXT,
            creation_utc INTEGER,
            expires_utc INTEGER,
            is_secure INTEGER,
            is_httponly INTEGER
        );
        CREATE TABLE sessions (
            id INTEGER PRIMARY KEY,
            session_type TEXT,
            start_time INTEGER,
            end_time INTEGER,
            tab_count INTEGER
        );
        CREATE TABLE extensions (
            id INTEGER PRIMARY KEY,
            name TEXT,
            version TEXT,
            enabled INTEGER,
            action TEXT,
            install_time INTEGER
        );
        """
    )
    conn.execute(
        "INSERT INTO urls (id, url, title, visit_count, typed_count, last_visit_time) VALUES "
        "(1, 'https://redirect.example/start', 'Redirect Start', 1, 0, 1700000000), "
        "(2, 'https://example.com/final', 'Final Page', 2, 1, 1700000050), "
        "(3, 'https://www.google.com/search?q=forensics', 'Search', 1, 0, 1700000060)"
    )
    conn.execute(
        "INSERT INTO visits (id, url, visit_time, from_visit, transition, visit_duration) VALUES "
        "(1, 1, 1700000000, 0, 1, 100), "
        "(2, 2, 1700000050, 1, 2, 200)"
    )
    conn.execute(
        "INSERT INTO downloads (id, url, target_path, start_time, received_bytes, total_bytes, state) VALUES "
        "(1, 'https://example.com/done.zip', '/sdcard/Download/done.zip', 1700000100, 100, 100, 1), "
        "(2, 'https://example.com/partial.bin', '/sdcard/Download/partial.bin', 1700000110, 40, 100, 2)"
    )
    conn.execute(
        "INSERT INTO bookmarks (id, url, title, folder, date_added, date_modified, is_deleted, parent) VALUES "
        "(1, 'https://bookmark.example', 'Active Bookmark', 'Bar', 1700000200, NULL, 0, 0), "
        "(2, 'https://old.example', 'Deleted Bookmark', 'Other', 1700000210, NULL, 1, 1), "
        "(3, 'https://changed.example', 'Modified Bookmark', 'Bar', 1700000220, 1700000230, 0, 0)"
    )
    conn.execute("INSERT INTO keyword_search_terms (keyword_id, url_id, term) VALUES (1, 3, 'forensics query')")
    conn.execute("INSERT INTO keyword_search_terms (keyword_id, url_id, term) VALUES (2, 3, 'forensics query')")
    conn.execute(
        "INSERT INTO cookies (id, host_key, name, path, creation_utc, expires_utc, is_secure, is_httponly) VALUES "
        "(1, '.example.com', 'sid', '/', 1700000300, 1700000400, 1, 1)"
    )
    conn.execute(
        "INSERT INTO sessions (id, session_type, start_time, end_time, tab_count) VALUES "
        "(1, 'restore_on_startup', 1700000500, 1700000600, 3)"
    )
    conn.execute(
        "INSERT INTO extensions (id, name, version, enabled, action, install_time) VALUES "
        "(1, 'Ad Blocker', '1.0', 1, 'install', 1700000700), "
        "(2, 'Old Tool', '2.1', 0, 'remove', 1700000800)"
    )
    conn.commit()
    conn.close()


def _create_top_sites_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE top_sites (
            id INTEGER PRIMARY KEY,
            url TEXT,
            title TEXT,
            url_rank INTEGER,
            last_updated INTEGER
        );
        """
    )
    conn.execute(
        "INSERT INTO top_sites (id, url, title, url_rank, last_updated) VALUES "
        "(1, 'https://topsite.example', 'Top Site', 1, 1700000900)"
    )
    conn.commit()
    conn.close()


def _create_preferences_file(path: Path) -> None:
    payload = {
        "profile": {
            "name": "Person 1",
            "created_by_version": "120.0.0.0",
            "content_settings": {
                "exceptions": {
                    "geolocation": {"https://example.com,*": {"setting": 1}},
                    "notifications": {"https://notify.example,*": {"setting": 2}},
                }
            },
            "local_storage": {"https://example.com": {"theme": {}, "prefs": {}}},
            "session_storage": {"https://example.com": {"session_key": {}}},
            "indexeddb": {"https://example.com": {"app_db": {}}},
        }
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def _create_shared_url_history_db(path: Path, *, url: str = "https://shared.example/page") -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, title TEXT, visit_count INTEGER, typed_count INTEGER, last_visit_time INTEGER);
        CREATE TABLE visits (id INTEGER PRIMARY KEY, url INTEGER, visit_time INTEGER);
        CREATE TABLE downloads (id INTEGER PRIMARY KEY, url TEXT, target_path TEXT, start_time INTEGER, received_bytes INTEGER, total_bytes INTEGER, state INTEGER);
        CREATE TABLE bookmarks (id INTEGER PRIMARY KEY, url TEXT, title TEXT, folder TEXT, date_added INTEGER);
        CREATE TABLE keyword_search_terms (keyword_id INTEGER PRIMARY KEY, url_id INTEGER, term TEXT);
        CREATE TABLE cookies (id INTEGER PRIMARY KEY, host_key TEXT, name TEXT, path TEXT, creation_utc INTEGER, expires_utc INTEGER, is_secure INTEGER, is_httponly INTEGER);
        CREATE TABLE sessions (id INTEGER PRIMARY KEY, session_type TEXT, start_time INTEGER, end_time INTEGER, tab_count INTEGER);
        """
    )
    conn.execute(
        "INSERT INTO urls (id, url, title, visit_count, typed_count, last_visit_time) VALUES (1, ?, 'Shared', 1, 0, 1700000000)",
        (url,),
    )
    conn.execute("INSERT INTO visits (id, url, visit_time) VALUES (1, 1, 1700000000)")
    conn.execute(
        "INSERT INTO bookmarks (id, url, title, folder, date_added) VALUES (1, ?, 'Shared Bookmark', 'Bar', 1700000100)",
        (url,),
    )
    conn.execute("INSERT INTO keyword_search_terms (keyword_id, url_id, term) VALUES (1, 1, 'shared search')")
    conn.commit()
    conn.close()


class BrowserAdvancedTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "browser_advanced.db")
        self.case_number = "CASE-BR-72"
        self.device_uid = "DEV-BR-72"
        self.evidence_root = Path(self._tmp.name) / "evidence"
        self.chrome_dir = self.evidence_root / "chrome_databases"
        self.brave_dir = self.evidence_root / "brave_databases"
        self.chrome_dir.mkdir(parents=True)
        self.brave_dir.mkdir(parents=True)
        self.engine = create_browser_engine(self.db_path)
        self.search = UnifiedBrowserSearchEngine(self.db_path)
        self.correlation = BrowserCorrelationEngine(self.db_path)
        self.analytics = BrowserAnalytics(self.db_path)
        self.artifact_repository = BrowserArtifactRepository(self.db_path)
        self.timeline_repository = TimelineRepository(self.db_path)
        self.chrome_parser = ChromeParser()
        self.brave_parser = BraveParser()

    def _context(self) -> ParserContext:
        return ParserContext(case_number=self.case_number, device_uid=self.device_uid, evidence_root=str(self.evidence_root))

    def _count_table(self, table: str) -> int:
        conn = sqlite3.connect(self.db_path)
        try:
            row = conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE case_number = ? AND device_uid = ?",
                (self.case_number, self.device_uid),
            ).fetchone()
            return int(row[0])
        finally:
            conn.close()

    def _parse_advanced_chrome(self) -> dict:
        _create_advanced_chromium_history_db(self.chrome_dir / "History")
        _create_top_sites_db(self.chrome_dir / "Top Sites")
        _create_preferences_file(self.chrome_dir / "Preferences")
        return self.engine.execute_parser("chrome", self._context(), publish_timeline=True)

    def test_advanced_artifacts_domains_navigation_and_metadata(self) -> None:
        result = self._parse_advanced_chrome()
        self.assertGreater(result["new_artifacts"], 0)
        self.assertGreater(self._count_table("browser_domains"), 0)
        self.assertGreater(self._count_table("browser_navigation"), 0)
        self.assertGreater(self._count_table("browser_top_sites"), 0)
        self.assertGreater(self._count_table("browser_permissions"), 0)
        self.assertGreater(self._count_table("browser_storage_metadata"), 0)
        self.assertGreater(self._count_table("browser_extensions"), 0)

        conn = sqlite3.connect(self.db_path)
        try:
            nav = conn.execute(
                "SELECT redirect_chain FROM browser_navigation WHERE case_number = ? AND redirect_chain IS NOT NULL AND redirect_chain != '' LIMIT 1",
                (self.case_number,),
            ).fetchone()
            self.assertIsNotNone(nav)
            self.assertIn("redirect.example", nav[0] or "")
        finally:
            conn.close()

    def test_phase72_timeline_events(self) -> None:
        self._parse_advanced_chrome()
        expected = {
            "bookmark_deleted",
            "bookmark_modified",
            "download_interrupted",
            "session_restored",
            "extension_installed",
            "extension_removed",
            "profile_created",
        }
        events = self.timeline_repository.filter(case_number=self.case_number, device_uid=self.device_uid, source="browser")
        found = {row["event_type"] for row in events}
        missing = expected - found
        self.assertFalse(missing, f"Missing timeline events: {missing}")

    def test_correlation_engine_cross_browser(self) -> None:
        shared_url = "https://shared.example/page"
        _create_shared_url_history_db(self.chrome_dir / "History", url=shared_url)
        _create_shared_url_history_db(self.brave_dir / "History", url=shared_url)
        self.engine.execute_parser("chrome", self._context(), publish_timeline=True)
        self.engine.execute_parser("brave", self._context(), publish_timeline=True)

        multi = self.correlation.urls_visited_in_multiple_browsers(self.case_number, self.device_uid)
        self.assertTrue(any(shared_url.lower() in row["url"].lower() for row in multi))

        dup_bookmarks = self.correlation.duplicate_bookmarks(self.case_number, self.device_uid)
        self.assertGreaterEqual(len(dup_bookmarks), 1)

        repeated = self.correlation.repeated_searches(self.case_number, self.device_uid)
        self.assertTrue(any(row["search_term"] == "shared search" for row in repeated))

        common = self.correlation.common_domains(self.case_number, self.device_uid)
        self.assertTrue(any("shared.example" in row["domain"] for row in common))

        merged = self.correlation.merged_browsing_history(self.case_number, self.device_uid, limit=20)
        self.assertGreaterEqual(len(merged), 2)

        timeline = self.correlation.cross_browser_activity_timeline(self.case_number, self.device_uid, limit=50)
        self.assertGreaterEqual(len(timeline), 2)

        summary = self.correlation.summary(self.case_number, self.device_uid)
        self.assertIn("urls_visited_in_multiple_browsers", summary)

    def test_analytics_summary(self) -> None:
        self._parse_advanced_chrome()
        summary = self.analytics.summary(self.case_number, self.device_uid)
        self.assertGreater(len(summary["browser_usage"]), 0)
        self.assertGreater(len(summary["most_visited_domains"]), 0)
        self.assertGreaterEqual(len(summary["top_downloads"]), 1)
        self.assertGreaterEqual(summary["session_statistics"]["session_count"], 1)
        self.assertGreaterEqual(len(summary["extension_inventory"]), 1)
        overlap = summary["cross_browser_overlap"]
        self.assertIn("shared_urls", overlap)

    def test_expanded_search_filters(self) -> None:
        self._parse_advanced_chrome()
        domain_hits = self.search.search(
            {"case_number": self.case_number, "domain": "example.com", "artifact_type": "domain"}
        )
        self.assertGreater(domain_hits.total, 0)

        bookmark_hits = self.search.search(
            {"case_number": self.case_number, "bookmark_name": "Active", "artifact_type": "bookmark"}
        )
        self.assertGreater(bookmark_hits.total, 0)

        extension_hits = self.search.search(
            {"case_number": self.case_number, "extension_name": "Ad Blocker", "artifact_type": "extension"}
        )
        self.assertGreater(extension_hits.total, 0)

        cookie_hits = self.search.search(
            {"case_number": self.case_number, "cookie_domain": "example.com", "artifact_type": "cookie"}
        )
        self.assertGreater(cookie_hits.total, 0)

        download_hits = self.search.search(
            {"case_number": self.case_number, "download_filename": "partial.bin", "artifact_type": "download"}
        )
        self.assertGreater(download_hits.total, 0)

        navigation_hits = self.search.search(
            {"case_number": self.case_number, "url": "final", "artifact_type": "navigation"}
        )
        self.assertGreater(navigation_hits.total, 0)

    def test_duplicate_handling_and_engine_facade(self) -> None:
        self._parse_advanced_chrome()
        second = self.engine.execute_parser("chrome", self._context(), publish_timeline=True)
        self.assertEqual(second["new_artifacts"], 0)
        self.assertTrue(hasattr(self.engine, "analytics"))
        self.assertTrue(hasattr(self.engine, "correlation"))

    def test_large_dataset_performance(self) -> None:
        conn = sqlite3.connect(self.chrome_dir / "History")
        conn.executescript(
            """
            CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, title TEXT, visit_count INTEGER, typed_count INTEGER, last_visit_time INTEGER);
            CREATE TABLE visits (id INTEGER PRIMARY KEY, url INTEGER, visit_time INTEGER);
            CREATE TABLE downloads (id INTEGER PRIMARY KEY, url TEXT, target_path TEXT, start_time INTEGER, received_bytes INTEGER, total_bytes INTEGER, state INTEGER);
            CREATE TABLE bookmarks (id INTEGER PRIMARY KEY, url TEXT, title TEXT, folder TEXT, date_added INTEGER);
            CREATE TABLE keyword_search_terms (keyword_id INTEGER PRIMARY KEY, url_id INTEGER, term TEXT);
            CREATE TABLE cookies (id INTEGER PRIMARY KEY, host_key TEXT, name TEXT, path TEXT, creation_utc INTEGER, expires_utc INTEGER, is_secure INTEGER, is_httponly INTEGER);
            CREATE TABLE sessions (id INTEGER PRIMARY KEY, session_type TEXT, start_time INTEGER, end_time INTEGER, tab_count INTEGER);
            """
        )
        for i in range(800):
            conn.execute(
                "INSERT INTO urls (id, url, title, visit_count, typed_count, last_visit_time) VALUES (?, ?, ?, 1, 0, ?)",
                (1000 + i, f"https://bulk.example/{i}", f"Bulk {i}", 1700100000 + i),
            )
        conn.commit()
        conn.close()

        start = time.perf_counter()
        result = self.engine.execute_parser("chrome", self._context(), publish_timeline=False)
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, 20.0)
        self.assertGreater(result["new_artifacts"], 800)
        self.assertGreater(self._count_table("browser_domains"), 0)


if __name__ == "__main__":
    unittest.main()
