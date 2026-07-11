"""Repository for the ``messaging_apps`` table.

A tiny lookup table: one row per registered messaging application
(``app_key`` -> display name/package). Populated by
:class:`core.messaging.app_registry.MessagingAppRegistry` when a
:class:`~core.messaging.parser_base.MessagingParser` is registered -- the
table itself carries no app-specific logic, only bookkeeping metadata, so
adding WhatsApp/Telegram/Signal/etc. later never requires a schema change.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from database.mft_database import MFTDatabase, get_db


class MessagingAppRepository:
    """CRUD for the ``messaging_apps`` lookup table."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self):
        return self.db._connect()

    def register(self, app_key: str, display_name: str, package_name: Optional[str] = None) -> Dict[str, Any]:
        """Idempotent upsert: registering the same ``app_key`` twice just refreshes its metadata."""
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO messaging_apps (app_key, display_name, package_name, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(app_key) DO UPDATE SET
                    display_name = excluded.display_name,
                    package_name = excluded.package_name
                """,
                (app_key, display_name, package_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            )
            conn.commit()
        finally:
            conn.close()
        return self.find_by_key(app_key)

    def find_by_key(self, app_key: str) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM messaging_apps WHERE app_key = ?", (app_key,)).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def list_all(self) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM messaging_apps ORDER BY display_name").fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()
