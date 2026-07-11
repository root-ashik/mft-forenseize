"""Read-only access to an acquired Telegram ``cache4.db`` copy.

SQL is confined to this module. :class:`~core.messaging.parsers.telegram_parser.TelegramParser`
maps rows into framework models; it never executes SQL directly.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from core.messaging.errors import ParserValidationResult
from core.messaging.parsers.telegram_schema import (
    CHAT_TABLE_ALIASES,
    DIALOG_TABLE_ALIASES,
    MESSAGE_TABLE_ALIASES,
    OPTIONAL_TELEGRAM_TABLES,
    PARTICIPANT_TABLE_ALIASES,
    USER_TABLE_ALIASES,
    map_media_type,
)

SQLITE_HEADER = b"SQLite format 3\x00"
REQUIRED_TABLES = MESSAGE_TABLE_ALIASES
SUPPORTED_USER_VERSION_MAX = 200


@dataclass
class TelegramUserRow:
    uid: int
    username: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone: Optional[str] = None
    is_bot: bool = False


@dataclass
class TelegramDialogRow:
    dialog_uid: int
    uid: int
    date: Optional[int] = None
    unread_count: Optional[int] = None
    pinned: bool = False
    archived: bool = False


@dataclass
class TelegramChatRow:
    uid: int
    title: Optional[str] = None
    about: Optional[str] = None
    participants_count: Optional[int] = None
    creator_uid: Optional[int] = None
    date: Optional[int] = None
    is_broadcast: bool = False
    is_megagroup: bool = False


@dataclass
class TelegramMessageRow:
    message_id: int
    dialog_uid: int
    from_uid: Optional[int]
    date: Optional[int]
    body: Optional[str]
    media_code: int
    reply_to_mid: Optional[int] = None
    fwd_from_uid: Optional[int] = None
    edit_date: Optional[int] = None
    pinned: bool = False
    read_state: Optional[int] = None
    from_me: bool = False
    media_name: Optional[str] = None
    media_mime_type: Optional[str] = None
    media_size: Optional[int] = None
    media_duration: Optional[int] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    location_title: Optional[str] = None
    location_address: Optional[str] = None
    poll_question: Optional[str] = None
    poll_options: List[str] = field(default_factory=list)
    poll_votes: Dict[str, int] = field(default_factory=dict)
    reactions: List[Tuple[int, str, Optional[int]]] = field(default_factory=list)


@dataclass
class TelegramParticipantRow:
    chat_uid: int
    user_uid: int
    is_admin: bool = False
    joined_date: Optional[int] = None
    left_date: Optional[int] = None
    username: Optional[str] = None
    display_name: Optional[str] = None


@dataclass
class TelegramCallRow:
    call_id: int
    uid: int
    date: Optional[int]
    duration: Optional[int]
    video: bool = False
    missed: bool = False
    outgoing: bool = False


def normalize_timestamp(raw: Optional[int]) -> str:
    if raw is None:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    value = int(raw)
    if value > 10_000_000_000:
        value = value // 1000
    return datetime.fromtimestamp(value, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def uid_to_external_id(uid: int) -> str:
    return f"tg-{uid}"


def _table_columns(conn: sqlite3.Connection, table: str) -> Set[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {row[1] for row in rows}


def _pick_column(columns: Set[str], *candidates: str) -> Optional[str]:
    for candidate in candidates:
        if candidate in columns:
            return candidate
    return None


def _pick_table(conn: sqlite3.Connection, aliases: Tuple[str, ...]) -> Optional[str]:
    existing = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    for alias in aliases:
        if alias in existing:
            return alias
    return None


def validate_telegram_database(path: str | Path) -> ParserValidationResult:
    db_path = Path(path)
    if not db_path.exists():
        return ParserValidationResult.fail(f"Database file not found: {db_path}")

    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        return ParserValidationResult.fail(f"Cannot open database: {exc}")

    try:
        header = db_path.read_bytes()[:16]
        if not header.startswith(SQLITE_HEADER):
            return ParserValidationResult.fail("Database file is not a valid SQLite database")

        integrity = conn.execute("PRAGMA integrity_check").fetchone()
        if not integrity or integrity[0] != "ok":
            return ParserValidationResult.fail(f"Database integrity check failed: {integrity}")

        user_version_row = conn.execute("PRAGMA user_version").fetchone()
        schema_version = int(user_version_row[0]) if user_version_row else 0
        if schema_version > SUPPORTED_USER_VERSION_MAX:
            return ParserValidationResult.fail(
                f"Unsupported Telegram schema user_version={schema_version} (max {SUPPORTED_USER_VERSION_MAX})"
            )

        messages_table = _pick_table(conn, MESSAGE_TABLE_ALIASES)
        if not messages_table:
            missing = list(MESSAGE_TABLE_ALIASES)
            return ParserValidationResult.fail(
                f"Missing required messages table; expected one of: {', '.join(missing)}",
                warnings=[f"missing_tables={missing}"],
            )

        warnings: List[str] = []
        existing_tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        missing_optional = [table for table in OPTIONAL_TELEGRAM_TABLES if table not in existing_tables]
        if missing_optional:
            warnings.append(f"Optional tables not present: {', '.join(missing_optional)}")

        msg_columns = _table_columns(conn, messages_table)
        if not _pick_column(msg_columns, "mid", "id", "_id"):
            warnings.append(f"Messages table '{messages_table}' has no recognizable message id column")

        return ParserValidationResult.ok(schema_version=schema_version, warnings=warnings)
    except sqlite3.Error as exc:
        return ParserValidationResult.fail(f"Database validation failed: {exc}")
    finally:
        conn.close()


class TelegramDatabaseReader:
    """Read-only Telegram cache database accessor with dynamic schema detection."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.warnings: List[str] = []
        self._conn: Optional[sqlite3.Connection] = None
        self.schema_version: Optional[int] = None
        self.messages_table: Optional[str] = None
        self.dialogs_table: Optional[str] = None
        self.users_table: Optional[str] = None
        self.chats_table: Optional[str] = None
        self.participants_table: Optional[str] = None
        self._message_columns: Set[str] = set()
        self._dialog_columns: Set[str] = set()
        self._user_columns: Set[str] = set()
        self._chat_columns: Set[str] = set()
        self._participant_columns: Set[str] = set()
        self._users_cache: Dict[int, TelegramUserRow] = {}
        self._chats_cache: Dict[int, TelegramChatRow] = {}
        self._media_cache: Dict[int, Dict[str, Any]] = {}
        self._location_cache: Dict[int, Dict[str, Any]] = {}
        self._poll_cache: Dict[int, Dict[str, Any]] = {}
        self._reaction_cache: Dict[int, List[Tuple[int, str, Optional[int]]]] = {}

    def __enter__(self) -> "TelegramDatabaseReader":
        self._conn = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True)
        self._conn.row_factory = sqlite3.Row
        try:
            version_row = self._conn.execute("PRAGMA user_version").fetchone()
            self.schema_version = int(version_row[0]) if version_row else 0
            self.messages_table = _pick_table(self._conn, MESSAGE_TABLE_ALIASES)
            self.dialogs_table = _pick_table(self._conn, DIALOG_TABLE_ALIASES)
            self.users_table = _pick_table(self._conn, USER_TABLE_ALIASES)
            self.chats_table = _pick_table(self._conn, CHAT_TABLE_ALIASES)
            self.participants_table = _pick_table(self._conn, PARTICIPANT_TABLE_ALIASES)
            if self.messages_table:
                self._message_columns = _table_columns(self._conn, self.messages_table)
            if self.dialogs_table:
                self._dialog_columns = _table_columns(self._conn, self.dialogs_table)
            if self.users_table:
                self._user_columns = _table_columns(self._conn, self.users_table)
            if self.chats_table:
                self._chat_columns = _table_columns(self._conn, self.chats_table)
            if self.participants_table:
                self._participant_columns = _table_columns(self._conn, self.participants_table)
            self._load_optional_caches()
        except Exception:
            self._conn.close()
            self._conn = None
            raise
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def _load_optional_caches(self) -> None:
        assert self._conn is not None
        if "message_media" in self._existing_tables():
            for row in self._conn.execute("SELECT * FROM message_media").fetchall():
                mid = row["mid"] if "mid" in row.keys() else row["id"]
                self._media_cache[int(mid)] = dict(row)
        if "message_locations" in self._existing_tables():
            for row in self._conn.execute("SELECT * FROM message_locations").fetchall():
                mid = row["mid"] if "mid" in row.keys() else row["id"]
                self._location_cache[int(mid)] = dict(row)
        if "message_polls" in self._existing_tables():
            for row in self._conn.execute("SELECT * FROM message_polls").fetchall():
                mid = row["mid"] if "mid" in row.keys() else row["id"]
                entry = self._poll_cache.setdefault(int(mid), {"options": [], "votes": {}})
                if "question" in row.keys():
                    entry["question"] = row["question"]
        if "poll_options" in self._existing_tables():
            for row in self._conn.execute("SELECT * FROM poll_options").fetchall():
                mid = int(row["mid"])
                entry = self._poll_cache.setdefault(mid, {"options": [], "votes": {}})
                option_text = row["option_text"]
                entry["options"].append(option_text)
                if "vote_count" in row.keys() and row["vote_count"] is not None:
                    entry["votes"][option_text] = int(row["vote_count"])
        if "message_reactions" in self._existing_tables():
            for row in self._conn.execute("SELECT * FROM message_reactions").fetchall():
                mid = int(row["mid"])
                self._reaction_cache.setdefault(mid, []).append(
                    (int(row["uid"]), str(row["reaction"]), row["date"] if "date" in row.keys() else None)
                )

    def _existing_tables(self) -> Set[str]:
        assert self._conn is not None
        return {row[0] for row in self._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

    def iter_dialogs(self) -> Iterator[TelegramDialogRow]:
        assert self._conn is not None and self.messages_table
        if self.dialogs_table:
            uid_col = _pick_column(self._dialog_columns, "uid", "did")
            date_col = _pick_column(self._dialog_columns, "date", "last_message_date")
            unread_col = _pick_column(self._dialog_columns, "unread_count", "unread")
            pinned_col = _pick_column(self._dialog_columns, "pinned", "pin")
            archived_col = _pick_column(self._dialog_columns, "archived")
            did_col = _pick_column(self._dialog_columns, "did", "uid", "id")
            if uid_col and did_col:
                query = f"SELECT * FROM {self.dialogs_table}"
                for row in self._conn.execute(query):
                    if row[uid_col] is None:
                        self.warnings.append(f"Skipping dialog row with null uid in {self.dialogs_table}")
                        continue
                    yield TelegramDialogRow(
                        dialog_uid=int(row[did_col]),
                        uid=int(row[uid_col]),
                        date=row[date_col] if date_col else None,
                        unread_count=row[unread_col] if unread_col else None,
                        pinned=bool(row[pinned_col]) if pinned_col else False,
                        archived=bool(row[archived_col]) if archived_col else False,
                    )
                return

        uid_col = _pick_column(self._message_columns, "uid", "dialog_id", "chat_id")
        if not uid_col:
            self.warnings.append("Cannot enumerate dialogs; missing uid column on messages table")
            return
        for (uid,) in self._conn.execute(f"SELECT DISTINCT {uid_col} FROM {self.messages_table} ORDER BY {uid_col}"):
            yield TelegramDialogRow(dialog_uid=int(uid), uid=int(uid))

    def user_for_uid(self, uid: Optional[int]) -> Optional[TelegramUserRow]:
        if uid is None:
            return None
        if uid in self._users_cache:
            return self._users_cache[uid]
        assert self._conn is not None
        if not self.users_table:
            return None
        uid_col = _pick_column(self._user_columns, "uid", "id", "_id")
        if not uid_col:
            return None
        row = self._conn.execute(
            f"SELECT * FROM {self.users_table} WHERE {uid_col} = ? LIMIT 1",
            (uid,),
        ).fetchone()
        if not row:
            return None
        user = TelegramUserRow(
            uid=int(row[uid_col]),
            username=row["username"] if "username" in row.keys() else None,
            first_name=row["first_name"] if "first_name" in row.keys() else None,
            last_name=row["last_name"] if "last_name" in row.keys() else None,
            phone=row["phone"] if "phone" in row.keys() else None,
            is_bot=bool(row["bot"]) if "bot" in row.keys() else False,
        )
        self._users_cache[uid] = user
        return user

    def chat_for_uid(self, uid: int) -> Optional[TelegramChatRow]:
        if uid in self._chats_cache:
            return self._chats_cache[uid]
        assert self._conn is not None
        if not self.chats_table:
            return None
        uid_col = _pick_column(self._chat_columns, "uid", "id", "_id")
        if not uid_col:
            return None
        row = self._conn.execute(
            f"SELECT * FROM {self.chats_table} WHERE {uid_col} = ? LIMIT 1",
            (uid,),
        ).fetchone()
        if not row:
            return None
        chat = TelegramChatRow(
            uid=int(row[uid_col]),
            title=row["title"] if "title" in row.keys() else None,
            about=row["about"] if "about" in row.keys() else None,
            participants_count=row["participants_count"] if "participants_count" in row.keys() else None,
            creator_uid=row["creator_uid"] if "creator_uid" in row.keys() else None,
            date=row["date"] if "date" in row.keys() else None,
            is_broadcast=bool(row["broadcast"]) if "broadcast" in row.keys() else False,
            is_megagroup=bool(row["megagroup"]) if "megagroup" in row.keys() else False,
        )
        self._chats_cache[uid] = chat
        return chat

    def iter_participants(self, chat_uid: int) -> Iterator[TelegramParticipantRow]:
        assert self._conn is not None
        if not self.participants_table:
            return iter(())
        chat_col = _pick_column(self._participant_columns, "chat_uid", "chat_id", "gid")
        user_col = _pick_column(self._participant_columns, "user_uid", "uid", "user_id")
        admin_col = _pick_column(self._participant_columns, "admin", "is_admin")
        joined_col = _pick_column(self._participant_columns, "joined_date", "date")
        left_col = _pick_column(self._participant_columns, "left_date")
        if not chat_col or not user_col:
            return iter(())
        query = f"SELECT * FROM {self.participants_table} WHERE {chat_col} = ?"
        for row in self._conn.execute(query, (chat_uid,)):
            user_uid = int(row[user_col])
            user = self.user_for_uid(user_uid)
            display_name = None
            username = None
            if user:
                display_name = " ".join(part for part in (user.first_name, user.last_name) if part).strip() or None
                username = user.username
            yield TelegramParticipantRow(
                chat_uid=chat_uid,
                user_uid=user_uid,
                is_admin=bool(row[admin_col]) if admin_col else False,
                joined_date=row[joined_col] if joined_col else None,
                left_date=row[left_col] if left_col else None,
                username=username,
                display_name=display_name,
            )

    def iter_messages_for_dialog(self, dialog: TelegramDialogRow) -> Iterator[TelegramMessageRow]:
        assert self._conn is not None and self.messages_table
        uid_col = _pick_column(self._message_columns, "uid", "dialog_id", "chat_id")
        mid_col = _pick_column(self._message_columns, "mid", "id", "_id")
        from_col = _pick_column(self._message_columns, "from_uid", "sender_uid", "user_id")
        date_col = _pick_column(self._message_columns, "date", "timestamp")
        body_col = _pick_column(self._message_columns, "message", "data", "body")
        media_col = _pick_column(self._message_columns, "media", "media_type")
        reply_col = _pick_column(self._message_columns, "reply_to_mid", "reply_to", "reply_to_msg_id")
        fwd_col = _pick_column(self._message_columns, "fwd_from_uid", "fwd_from")
        edit_col = _pick_column(self._message_columns, "edit_date", "edited")
        pinned_col = _pick_column(self._message_columns, "pinned")
        read_col = _pick_column(self._message_columns, "read_state", "read")
        out_col = _pick_column(self._message_columns, "out", "from_me", "is_out")
        if not uid_col or not mid_col:
            self.warnings.append(f"Cannot read messages for dialog {dialog.uid}; missing uid/mid columns")
            return

        query = f"SELECT * FROM {self.messages_table} WHERE {uid_col} = ? ORDER BY {date_col or mid_col}"
        for row in self._conn.execute(query, (dialog.uid,)):
            message_id = int(row[mid_col])
            media_code = int(row[media_col]) if media_col and row[media_col] is not None else 0
            media_info = self._media_cache.get(message_id, {})
            location_info = self._location_cache.get(message_id, {})
            poll_info = self._poll_cache.get(message_id, {})
            yield TelegramMessageRow(
                message_id=message_id,
                dialog_uid=dialog.uid,
                from_uid=int(row[from_col]) if from_col and row[from_col] is not None else None,
                date=row[date_col] if date_col else None,
                body=row[body_col] if body_col else None,
                media_code=media_code,
                reply_to_mid=int(row[reply_col]) if reply_col and row[reply_col] is not None else None,
                fwd_from_uid=int(row[fwd_col]) if fwd_col and row[fwd_col] is not None else None,
                edit_date=int(row[edit_col]) if edit_col and row[edit_col] not in (None, 0) else None,
                pinned=bool(row[pinned_col]) if pinned_col else False,
                read_state=int(row[read_col]) if read_col and row[read_col] is not None else None,
                from_me=bool(row[out_col]) if out_col else False,
                media_name=media_info.get("file_name"),
                media_mime_type=media_info.get("mime_type"),
                media_size=media_info.get("size"),
                media_duration=media_info.get("duration"),
                latitude=location_info.get("latitude"),
                longitude=location_info.get("longitude"),
                location_title=location_info.get("title"),
                location_address=location_info.get("address"),
                poll_question=poll_info.get("question"),
                poll_options=list(poll_info.get("options", [])),
                poll_votes=dict(poll_info.get("votes", {})),
                reactions=list(self._reaction_cache.get(message_id, [])),
            )

    def reply_external_id(self, reply_to_mid: Optional[int]) -> Optional[str]:
        if reply_to_mid is None:
            return None
        return f"tg-msg-{reply_to_mid}"

    def map_message_type(self, row: TelegramMessageRow) -> str:
        if row.poll_question:
            return "text"
        if row.latitude is not None and row.longitude is not None:
            return "location"
        return map_media_type(row.media_code, mime_type=row.media_mime_type)

    def iter_call_log(self) -> Iterator[TelegramCallRow]:
        assert self._conn is not None
        if "calls" not in self._existing_tables():
            return iter(())
        for row in self._conn.execute("SELECT * FROM calls"):
            keys = row.keys()
            yield TelegramCallRow(
                call_id=int(row["call_id"] if "call_id" in keys else row["id"]),
                uid=int(row["uid"]),
                date=row["date"] if "date" in keys else None,
                duration=row["duration"] if "duration" in keys else None,
                video=bool(row["video"]) if "video" in keys else False,
                missed=bool(row["missed"]) if "missed" in keys else False,
                outgoing=bool(row["outgoing"]) if "outgoing" in keys else False,
            )
