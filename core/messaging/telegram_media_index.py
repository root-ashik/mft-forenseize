"""Index Telegram message_media rows from acquired cache databases."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Dict, Optional, Tuple

from core.messaging.telegram_config import DATABASE_FILENAMES, KNOWN_DATABASE_NAMES

_FILENAME_COLUMNS = ("file_name", "name", "path", "file_path", "media_path")
_MIME_COLUMNS = ("mime_type", "mimetype")
_KEY_COLUMNS = ("mid", "id", "message_id")


class TelegramMediaIndex:
    """Map Telegram message ids to acquired media filenames."""

    def __init__(self, evidence_root: Optional[Path | str]) -> None:
        self.evidence_root = Path(evidence_root) if evidence_root else None
        self._by_message_id: Dict[int, Dict[str, Optional[str]]] = {}
        self._loaded = False

    def load(self) -> None:
        if self._loaded or not self.evidence_root or not self.evidence_root.exists():
            self._loaded = True
            return
        candidates = [
            path
            for path in self.evidence_root.rglob("*.db")
            if path.name in DATABASE_FILENAMES or path.name in KNOWN_DATABASE_NAMES
        ]
        preferred = next((path for path in candidates if path.name == "cache4.db"), None)
        if preferred is None and candidates:
            preferred = max(candidates, key=lambda path: path.stat().st_size)
        if preferred is not None:
            self._load_db(preferred)
        self._loaded = True

    def _load_db(self, db_path: Path) -> None:
        try:
            conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "message_media" not in tables:
                conn.close()
                return
            columns = {row[1] for row in conn.execute("PRAGMA table_info(message_media)").fetchall()}
            key_col = next((name for name in _KEY_COLUMNS if name in columns), None)
            if not key_col:
                conn.close()
                return
            name_col = next((name for name in _FILENAME_COLUMNS if name in columns), None)
            mime_col = next((name for name in _MIME_COLUMNS if name in columns), None)
            if not name_col:
                conn.close()
                return
            for row in conn.execute("SELECT * FROM message_media"):
                message_id = int(row[key_col])
                filename = str(row[name_col]).strip() if row[name_col] else None
                if not filename:
                    continue
                basename = Path(filename.replace("\\", "/")).name
                mime_type = str(row[mime_col]).strip() if mime_col and row[mime_col] else None
                self._by_message_id[message_id] = {
                    "filename": basename,
                    "mime_type": mime_type,
                }
            conn.close()
        except (sqlite3.Error, OSError, ValueError):
            return

    def lookup(self, external_message_id: Optional[str]) -> Optional[Tuple[str, Optional[str]]]:
        """Return ``(filename, mime_type)`` for a ``tg-msg-<id>`` external id."""
        if not external_message_id or not external_message_id.startswith("tg-msg-"):
            return None
        self.load()
        try:
            message_id = int(external_message_id.rsplit("-", 1)[-1])
        except ValueError:
            return None
        entry = self._by_message_id.get(message_id)
        if not entry:
            return None
        filename = entry.get("filename")
        if not filename:
            return None
        return filename, entry.get("mime_type")
