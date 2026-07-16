"""Load Telegram user display names from acquired cache databases."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Dict, Set, Tuple

from core.messaging.telegram_config import DATABASE_FILENAMES, KNOWN_DATABASE_NAMES

_USER_TABLE_ALIASES = ("users", "user_settings")
_UID_COLUMNS = ("uid", "id", "_id")


def _pick_table(conn: sqlite3.Connection, aliases: Tuple[str, ...]) -> str | None:
    existing = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for alias in aliases:
        if alias in existing:
            return alias
    return None


def _pick_column(columns: Set[str], *candidates: str) -> str | None:
    for candidate in candidates:
        if candidate in columns:
            return candidate
    return None


def _display_name_from_row(row: sqlite3.Row, uid_col: str) -> str | None:
    first = row["first_name"] if "first_name" in row.keys() else None
    last = row["last_name"] if "last_name" in row.keys() else None
    username = row["username"] if "username" in row.keys() else None
    display = " ".join(part for part in (first, last) if part).strip()
    if display:
        return display
    if username:
        return f"@{username}"
    phone = row["phone"] if "phone" in row.keys() else None
    if phone:
        return str(phone)
    return None


def load_telegram_contact_names(evidence_root: Path) -> Dict[str, str]:
    """Return profile identifier / uid / phone digit keys mapped to display names."""
    names: Dict[str, str] = {}
    if not evidence_root.exists():
        return names

    for db_path in evidence_root.rglob("*.db"):
        if db_path.name not in DATABASE_FILENAMES and db_path.name not in KNOWN_DATABASE_NAMES:
            continue
        try:
            conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            users_table = _pick_table(conn, _USER_TABLE_ALIASES)
            if not users_table:
                conn.close()
                continue
            columns = {row[1] for row in conn.execute(f"PRAGMA table_info({users_table})")}
            uid_col = _pick_column(columns, *_UID_COLUMNS)
            if not uid_col:
                conn.close()
                continue
            for row in conn.execute(f"SELECT * FROM {users_table}"):
                uid = row[uid_col]
                if uid is None:
                    continue
                label = _display_name_from_row(row, uid_col)
                if not label:
                    continue
                uid_text = str(int(uid))
                names[f"tg-{uid_text}"] = label
                names[uid_text] = label
                phone = row["phone"] if "phone" in row.keys() else None
                if phone:
                    digits = "".join(ch for ch in str(phone) if ch.isdigit())
                    if digits:
                        names[digits] = label
            conn.close()
        except sqlite3.Error:
            continue
    return names
