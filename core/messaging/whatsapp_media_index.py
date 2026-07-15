"""Index WhatsApp ``message_media`` rows from decrypted msgstore for runtime linking."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Dict, Optional, Tuple

_MEDIA_PATH_COLUMNS = ("file_path", "media_path", "path", "file_name", "name")
_MEDIA_NAME_COLUMNS = ("media_name", "file_name", "name")
_MIME_COLUMNS = ("mime_type", "mimetype")


def media_basename(media_path: Optional[str], media_name: Optional[str] = None) -> Optional[str]:
    """Return the on-disk filename for a WhatsApp media reference."""
    if media_name:
        name = str(media_name).strip()
        if name:
            return Path(name.replace("\\", "/")).name
    if media_path:
        path = str(media_path).strip()
        if path:
            return Path(path.replace("\\", "/")).name
    return None


class WhatsAppMediaIndex:
    """Map msgstore ``message_row_id`` to acquired media filenames."""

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
            for path in self.evidence_root.rglob("msgstore.db")
            if "decrypted" in path.parts
        ]
        preferred = next(
            (path for path in candidates if "backup_directory" in path.as_posix()),
            None,
        )
        if preferred is None and candidates:
            preferred = max(candidates, key=lambda path: path.stat().st_size)
        if preferred is not None:
            self._load_db(preferred)
        self._loaded = True

    def _load_db(self, db_path: Path) -> None:
        try:
            conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if "message_media" not in tables:
                conn.close()
                return
            columns = {
                row[1]
                for row in conn.execute("PRAGMA table_info(message_media)").fetchall()
            }
            key_col = next(
                (name for name in ("message_row_id", "message_id", "msg_id") if name in columns),
                None,
            )
            if not key_col:
                conn.close()
                return
            path_col = next((name for name in _MEDIA_PATH_COLUMNS if name in columns), None)
            name_col = next((name for name in _MEDIA_NAME_COLUMNS if name in columns), None)
            mime_col = next((name for name in _MIME_COLUMNS if name in columns), None)
            if not path_col and not name_col:
                conn.close()
                return
            select_parts = [f"mm.{key_col} AS message_id"]
            if path_col:
                select_parts.append(f"mm.{path_col} AS file_path")
            else:
                select_parts.append("NULL AS file_path")
            if name_col and name_col != path_col:
                select_parts.append(f"mm.{name_col} AS media_name")
            else:
                select_parts.append("NULL AS media_name")
            if mime_col:
                select_parts.append(f"mm.{mime_col} AS mime_type")
            else:
                select_parts.append("NULL AS mime_type")
            query = f"SELECT {', '.join(select_parts)} FROM message_media mm WHERE mm.{key_col} IS NOT NULL"
            for row in conn.execute(query):
                message_id = int(row["message_id"])
                self._by_message_id[message_id] = {
                    "file_path": row["file_path"],
                    "media_name": row["media_name"],
                    "mime_type": row["mime_type"],
                }
            conn.close()
        except (OSError, sqlite3.Error, ValueError):
            return

    def lookup(self, external_message_id: Optional[str]) -> Optional[Tuple[str, Optional[str]]]:
        """Return ``(basename, mime_type)`` for a ``wa-msg-<id>`` external id."""
        if not external_message_id or not str(external_message_id).startswith("wa-msg-"):
            return None
        try:
            message_id = int(str(external_message_id).rsplit("-", 1)[-1])
        except ValueError:
            return None
        self.load()
        row = self._by_message_id.get(message_id)
        if not row:
            return None
        basename = media_basename(row.get("file_path"), row.get("media_name"))
        if not basename:
            return None
        return basename, row.get("mime_type")
