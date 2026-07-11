"""Repository for normalized browser artifact tables."""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from database.mft_database import MFTDatabase, get_db


class BrowserArtifactRepository:
    """CRUD for all browser artifact tables with deduplication on external IDs."""

    _TABLES = {
        "history": ("browser_history", "history_id", "external_history_id"),
        "download": ("browser_downloads", "download_id", "external_download_id"),
        "bookmark": ("browser_bookmarks", "bookmark_id", "external_bookmark_id"),
        "search_term": ("browser_search_terms", "search_id", "external_search_id"),
        "cookie": ("browser_cookies", "cookie_id", "external_cookie_id"),
        "session": ("browser_sessions", "session_id", "external_session_id"),
        "autofill": ("browser_autofill", "autofill_id", "external_autofill_id"),
        "extension": ("browser_extensions", "extension_id", "external_extension_id"),
        "tab": ("browser_tabs", "tab_id", "external_tab_id"),
        "cache": ("browser_cache_index", "cache_id", "external_cache_id"),
        "favicon": ("browser_favicons", "favicon_id", "external_favicon_id"),
        "unknown": ("browser_unknown_artifacts", "unknown_id", "external_artifact_id"),
        "domain": ("browser_domains", "domain_id", "external_domain_id"),
        "navigation": ("browser_navigation", "navigation_id", "external_navigation_id"),
        "top_site": ("browser_top_sites", "top_site_id", "external_top_site_id"),
        "permission": ("browser_permissions", "permission_id", "external_permission_id"),
        "storage": ("browser_storage_metadata", "storage_id", "external_storage_id"),
    }

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self):
        return self.db._connect()

    def _find_existing(self, table: str, external_column: str, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                f"""
                SELECT * FROM {table}
                WHERE case_number = ? AND device_uid = ? AND app_key = ? AND profile_id = ? AND {external_column} = ?
                """,
                (
                    fields["case_number"],
                    fields["device_uid"],
                    fields["app_key"],
                    fields["profile_id"],
                    fields[external_column],
                ),
            ).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def _upsert(self, kind: str, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        table, pk_column, external_column = self._TABLES[kind]
        existing = self._find_existing(table, external_column, fields)
        if existing:
            return existing, False
        conn = self._connect()
        try:
            columns = ", ".join(fields.keys())
            placeholders = ", ".join("?" for _ in fields)
            cursor = conn.execute(
                f"INSERT INTO {table} ({columns}) VALUES ({placeholders})",
                tuple(fields.values()),
            )
            conn.commit()
            row = conn.execute(f"SELECT * FROM {table} WHERE {pk_column} = ?", (cursor.lastrowid,)).fetchone()
            return dict(row), True
        finally:
            conn.close()

    def upsert_history(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        return self._upsert("history", fields)

    def upsert_download(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        return self._upsert("download", fields)

    def upsert_bookmark(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        return self._upsert("bookmark", fields)

    def upsert_search_term(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        return self._upsert("search_term", fields)

    def upsert_cookie(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        return self._upsert("cookie", fields)

    def upsert_session(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        return self._upsert("session", fields)

    def upsert_autofill(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        return self._upsert("autofill", fields)

    def upsert_extension(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        return self._upsert("extension", fields)

    def upsert_tab(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        return self._upsert("tab", fields)

    def upsert_cache(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        return self._upsert("cache", fields)

    def upsert_favicon(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        return self._upsert("favicon", fields)

    def upsert_unknown(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        return self._upsert("unknown", fields)

    def upsert_domain(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        return self._upsert("domain", fields)

    def upsert_navigation(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        return self._upsert("navigation", fields)

    def upsert_top_site(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        return self._upsert("top_site", fields)

    def upsert_permission(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        return self._upsert("permission", fields)

    def upsert_storage(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        return self._upsert("storage", fields)

    def count_history(self, case_number: str, device_uid: str, app_key: Optional[str] = None) -> int:
        conn = self._connect()
        try:
            if app_key:
                row = conn.execute(
                    "SELECT COUNT(*) AS c FROM browser_history WHERE case_number = ? AND device_uid = ? AND app_key = ?",
                    (case_number, device_uid, app_key),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) AS c FROM browser_history WHERE case_number = ? AND device_uid = ?",
                    (case_number, device_uid),
                ).fetchone()
            return int(row["c"])
        finally:
            conn.close()
