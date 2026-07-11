"""Read-only access to an acquired Instagram Direct database copy."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from core.messaging.errors import ParserValidationResult
from core.messaging.parsers.instagram_schema import (
    MESSAGE_TABLE_ALIASES,
    PARTICIPANT_TABLE_ALIASES,
    RECIPIENT_TABLE_ALIASES,
    THREAD_TABLE_ALIASES,
    map_media_type,
)

SQLITE_HEADER = b"SQLite format 3\x00"
SUPPORTED_USER_VERSION_MAX = 500
OPTIONAL_TABLES = ("threads", "participants", "recipients", "attachments", "message_reactions", "message_locations")


@dataclass
class InstagramThreadRow:
    thread_id: int
    title: Optional[str] = None
    date: Optional[int] = None
    is_group: bool = False
    unread_count: Optional[int] = None


@dataclass
class InstagramRecipientRow:
    recipient_id: int
    username: Optional[str] = None
    profile_name: Optional[str] = None
    avatar: Optional[str] = None


@dataclass
class InstagramParticipantRow:
    thread_id: int
    recipient_id: int
    display_name: Optional[str] = None
    username: Optional[str] = None
    joined_date: Optional[int] = None
    left_date: Optional[int] = None


@dataclass
class InstagramMessageRow:
    message_id: int
    thread_id: int
    sender_id: Optional[int]
    timestamp: Optional[int]
    body: Optional[str]
    type_code: int
    from_me: bool = False
    read_state: Optional[int] = None
    reply_to_id: Optional[int] = None
    edit_timestamp: Optional[int] = None
    shared_url: Optional[str] = None
    shared_title: Optional[str] = None
    media_name: Optional[str] = None
    media_mime_type: Optional[str] = None
    media_size: Optional[int] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    location_address: Optional[str] = None
    reactions: List[Tuple[int, str, Optional[int]]] = field(default_factory=list)


def normalize_timestamp(raw: Optional[int]) -> str:
    if raw is None:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    value = int(raw)
    if value > 10_000_000_000:
        value = value // 1000
    return datetime.fromtimestamp(value, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def thread_to_external_id(thread_id: int) -> str:
    return f"ig-thread-{thread_id}"


def recipient_to_external_id(recipient_id: int) -> str:
    return f"ig-{recipient_id}"


def _table_columns(conn: sqlite3.Connection, table: str) -> Set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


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


def is_encrypted_instagram_db(path: Path) -> bool:
    try:
        header = path.read_bytes()[:16]
    except OSError:
        return False
    if header.startswith(SQLITE_HEADER):
        return False
    return "encrypt" in path.name.lower() or not header.startswith(b"SQLite")


def validate_instagram_database(path: str | Path) -> ParserValidationResult:
    db_path = Path(path)
    if not db_path.exists():
        return ParserValidationResult.fail(f"Database file not found: {db_path}")
    if is_encrypted_instagram_db(db_path):
        return ParserValidationResult.fail("Database appears encrypted; Instagram decryption is not supported")
    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        return ParserValidationResult.fail(f"Cannot open database: {exc}")
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()
        if not integrity or integrity[0] != "ok":
            return ParserValidationResult.fail(f"Database integrity check failed: {integrity}")
        schema_version = int(conn.execute("PRAGMA user_version").fetchone()[0] or 0)
        if schema_version > SUPPORTED_USER_VERSION_MAX:
            return ParserValidationResult.fail(f"Unsupported Instagram schema user_version={schema_version}")
        if not _pick_table(conn, MESSAGE_TABLE_ALIASES):
            return ParserValidationResult.fail(f"Missing message table; expected one of: {', '.join(MESSAGE_TABLE_ALIASES)}")
        existing = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        warnings = [f"Optional tables not present: {', '.join(t for t in OPTIONAL_TABLES if t not in existing)}"]
        return ParserValidationResult.ok(schema_version=schema_version, warnings=warnings)
    except sqlite3.Error as exc:
        return ParserValidationResult.fail(f"Database validation failed: {exc}")
    finally:
        conn.close()


class InstagramDatabaseReader:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.warnings: List[str] = []
        self._conn: Optional[sqlite3.Connection] = None
        self.schema_version: Optional[int] = None
        self.messages_table: Optional[str] = None
        self.threads_table: Optional[str] = None
        self.recipients_table: Optional[str] = None
        self.participants_table: Optional[str] = None
        self._message_columns: Set[str] = set()
        self._thread_columns: Set[str] = set()
        self._recipient_columns: Set[str] = set()
        self._participant_columns: Set[str] = set()
        self._attachment_cache: Dict[int, Dict[str, Any]] = {}
        self._location_cache: Dict[int, Dict[str, Any]] = {}
        self._reaction_cache: Dict[int, List[Tuple[int, str, Optional[int]]]] = {}
        self._recipient_cache: Dict[int, InstagramRecipientRow] = {}

    def __enter__(self) -> "InstagramDatabaseReader":
        self._conn = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True)
        self._conn.row_factory = sqlite3.Row
        try:
            self.schema_version = int(self._conn.execute("PRAGMA user_version").fetchone()[0] or 0)
            self.messages_table = _pick_table(self._conn, MESSAGE_TABLE_ALIASES)
            self.threads_table = _pick_table(self._conn, THREAD_TABLE_ALIASES)
            self.recipients_table = _pick_table(self._conn, RECIPIENT_TABLE_ALIASES)
            self.participants_table = _pick_table(self._conn, PARTICIPANT_TABLE_ALIASES)
            if self.messages_table:
                self._message_columns = _table_columns(self._conn, self.messages_table)
            if self.threads_table:
                self._thread_columns = _table_columns(self._conn, self.threads_table)
            if self.recipients_table:
                self._recipient_columns = _table_columns(self._conn, self.recipients_table)
            if self.participants_table:
                self._participant_columns = _table_columns(self._conn, self.participants_table)
            self._load_optional_caches()
        except Exception:
            self._conn.close()
            self._conn = None
            raise
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    def _existing_tables(self) -> Set[str]:
        assert self._conn
        return {row[0] for row in self._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

    def _load_optional_caches(self) -> None:
        assert self._conn
        if "attachments" in self._existing_tables():
            for row in self._conn.execute("SELECT * FROM attachments").fetchall():
                self._attachment_cache[int(row["message_id"])] = dict(row)
        if "message_locations" in self._existing_tables():
            for row in self._conn.execute("SELECT * FROM message_locations").fetchall():
                self._location_cache[int(row["message_id"])] = dict(row)
        if "message_reactions" in self._existing_tables():
            for row in self._conn.execute("SELECT * FROM message_reactions").fetchall():
                mid = int(row["message_id"])
                rid = int(row["recipient_id"] if "recipient_id" in row.keys() else row["author_id"])
                self._reaction_cache.setdefault(mid, []).append((rid, str(row["reaction"]), row["date"] if "date" in row.keys() else None))

    def recipient_for_id(self, recipient_id: Optional[int]) -> Optional[InstagramRecipientRow]:
        if recipient_id is None:
            return None
        if recipient_id in self._recipient_cache:
            return self._recipient_cache[recipient_id]
        assert self._conn
        if not self.recipients_table:
            return None
        id_col = _pick_column(self._recipient_columns, "_id", "recipient_id", "id")
        if not id_col:
            return None
        row = self._conn.execute(f"SELECT * FROM {self.recipients_table} WHERE {id_col} = ? LIMIT 1", (recipient_id,)).fetchone()
        if not row:
            return None
        recipient = InstagramRecipientRow(
            recipient_id=int(row[id_col]),
            username=row["username"] if "username" in row.keys() else None,
            profile_name=row["profile_name"] if "profile_name" in row.keys() else None,
            avatar=row["avatar"] if "avatar" in row.keys() else None,
        )
        self._recipient_cache[recipient_id] = recipient
        return recipient

    def iter_threads(self) -> Iterator[InstagramThreadRow]:
        assert self._conn and self.messages_table
        if self.threads_table:
            id_col = _pick_column(self._thread_columns, "_id", "thread_id", "id")
            title_col = _pick_column(self._thread_columns, "title", "name")
            date_col = _pick_column(self._thread_columns, "date", "created_at")
            group_col = _pick_column(self._thread_columns, "is_group", "group")
            unread_col = _pick_column(self._thread_columns, "unread_count")
            if id_col:
                for row in self._conn.execute(f"SELECT * FROM {self.threads_table}"):
                    yield InstagramThreadRow(
                        thread_id=int(row[id_col]),
                        title=row[title_col] if title_col else None,
                        date=row[date_col] if date_col else None,
                        is_group=bool(row[group_col]) if group_col else False,
                        unread_count=row[unread_col] if unread_col else None,
                    )
                return
        thread_col = _pick_column(self._message_columns, "thread_id", "thread")
        for (thread_id,) in self._conn.execute(f"SELECT DISTINCT {thread_col} FROM {self.messages_table}"):
            yield InstagramThreadRow(thread_id=int(thread_id))

    def iter_participants(self, thread_id: int) -> Iterator[InstagramParticipantRow]:
        assert self._conn
        if not self.participants_table:
            return iter(())
        thread_col = _pick_column(self._participant_columns, "thread_id", "thread")
        rid_col = _pick_column(self._participant_columns, "recipient_id", "user_id")
        joined_col = _pick_column(self._participant_columns, "joined_date", "date")
        left_col = _pick_column(self._participant_columns, "left_date")
        if not thread_col or not rid_col:
            return iter(())
        for row in self._conn.execute(f"SELECT * FROM {self.participants_table} WHERE {thread_col} = ?", (thread_id,)):
            recipient_id = int(row[rid_col])
            recipient = self.recipient_for_id(recipient_id)
            yield InstagramParticipantRow(
                thread_id=thread_id,
                recipient_id=recipient_id,
                display_name=recipient.profile_name if recipient else None,
                username=recipient.username if recipient else None,
                joined_date=row[joined_col] if joined_col else None,
                left_date=row[left_col] if left_col else None,
            )

    def iter_messages_for_thread(self, thread: InstagramThreadRow) -> Iterator[InstagramMessageRow]:
        assert self._conn and self.messages_table
        id_col = _pick_column(self._message_columns, "_id", "message_id", "id")
        thread_col = _pick_column(self._message_columns, "thread_id", "thread")
        sender_col = _pick_column(self._message_columns, "sender_id", "author_id", "recipient_id")
        ts_col = _pick_column(self._message_columns, "timestamp", "date_sent", "date")
        body_col = _pick_column(self._message_columns, "body", "text", "message")
        type_col = _pick_column(self._message_columns, "type", "msg_type")
        out_col = _pick_column(self._message_columns, "from_me", "outgoing")
        read_col = _pick_column(self._message_columns, "read_state", "read")
        reply_col = _pick_column(self._message_columns, "reply_to_id", "quote_id")
        edit_col = _pick_column(self._message_columns, "edit_timestamp")
        shared_url_col = _pick_column(self._message_columns, "shared_url", "share_url")
        shared_title_col = _pick_column(self._message_columns, "shared_title", "share_title")
        if not id_col or not thread_col:
            return
        for row in self._conn.execute(f"SELECT * FROM {self.messages_table} WHERE {thread_col} = ? ORDER BY {ts_col or id_col}", (thread.thread_id,)):
            mid = int(row[id_col])
            attachment = self._attachment_cache.get(mid, {})
            location = self._location_cache.get(mid, {})
            yield InstagramMessageRow(
                message_id=mid,
                thread_id=thread.thread_id,
                sender_id=int(row[sender_col]) if sender_col and row[sender_col] is not None else None,
                timestamp=row[ts_col] if ts_col else None,
                body=row[body_col] if body_col else None,
                type_code=int(row[type_col]) if type_col and row[type_col] is not None else 0,
                from_me=bool(row[out_col]) if out_col else False,
                read_state=int(row[read_col]) if read_col and row[read_col] is not None else None,
                reply_to_id=int(row[reply_col]) if reply_col and row[reply_col] is not None else None,
                edit_timestamp=int(row[edit_col]) if edit_col and row[edit_col] not in (None, 0) else None,
                shared_url=row[shared_url_col] if shared_url_col else None,
                shared_title=row[shared_title_col] if shared_title_col else None,
                media_name=attachment.get("file_name"),
                media_mime_type=attachment.get("mime_type") or attachment.get("content_type"),
                media_size=attachment.get("size"),
                latitude=location.get("latitude"),
                longitude=location.get("longitude"),
                location_address=location.get("address"),
                reactions=list(self._reaction_cache.get(mid, [])),
            )

    def reply_external_id(self, reply_to_id: Optional[int]) -> Optional[str]:
        return f"ig-msg-{reply_to_id}" if reply_to_id is not None else None

    def map_message_type(self, row: InstagramMessageRow) -> str:
        if row.latitude is not None and row.longitude is not None:
            return "location"
        return map_media_type(row.type_code, mime_type=row.media_mime_type)
