"""Read-only access to an acquired Signal ``signal.db`` copy.

SQL is confined to this module. :class:`~core.messaging.parsers.signal_parser.SignalParser`
maps rows into framework models; it never executes SQL directly.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from core.messaging.errors import ParserValidationResult
from core.messaging.parsers.signal_schema import (
    MESSAGE_TABLE_ALIASES,
    OPTIONAL_SIGNAL_TABLES,
    PARTICIPANT_TABLE_ALIASES,
    RECIPIENT_TABLE_ALIASES,
    THREAD_TABLE_ALIASES,
    map_message_type,
)

SQLITE_HEADER = b"SQLite format 3\x00"
SUPPORTED_USER_VERSION_MAX = 300


@dataclass
class SignalRecipientRow:
    recipient_id: int
    e164: Optional[str] = None
    username: Optional[str] = None
    profile_name: Optional[str] = None
    group_id: Optional[int] = None
    avatar: Optional[str] = None
    is_group: bool = False


@dataclass
class SignalThreadRow:
    thread_id: int
    recipient_id: Optional[int] = None
    group_id: Optional[int] = None
    title: Optional[str] = None
    date: Optional[int] = None
    unread_count: Optional[int] = None
    is_group: bool = False


@dataclass
class SignalMessageRow:
    message_id: int
    thread_id: int
    recipient_id: Optional[int]
    date_sent: Optional[int]
    date_received: Optional[int]
    body: Optional[str]
    type_code: int
    from_me: bool = False
    read_state: Optional[int] = None
    reply_to_id: Optional[int] = None
    edit_timestamp: Optional[int] = None
    forward_owner: Optional[str] = None
    expires_in: Optional[int] = None
    media_name: Optional[str] = None
    media_mime_type: Optional[str] = None
    media_size: Optional[int] = None
    media_duration: Optional[int] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    location_address: Optional[str] = None
    contact_name: Optional[str] = None
    reactions: List[Tuple[int, str, Optional[int]]] = field(default_factory=list)


@dataclass
class SignalParticipantRow:
    group_id: int
    recipient_id: int
    is_admin: bool = False
    joined_date: Optional[int] = None
    left_date: Optional[int] = None
    display_name: Optional[str] = None
    username: Optional[str] = None


@dataclass
class SignalCallRow:
    call_id: int
    thread_id: int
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


def thread_to_external_id(thread_id: int) -> str:
    return f"sig-thread-{thread_id}"


def recipient_to_external_id(recipient_id: int) -> str:
    return f"sig-{recipient_id}"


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


def is_encrypted_signal_db(path: Path) -> bool:
    try:
        header = path.read_bytes()[:16]
    except OSError:
        return False
    if header.startswith(SQLITE_HEADER):
        return False
    name = path.name.lower()
    return "encrypt" in name or not header.startswith(b"SQLite")


def validate_signal_database(path: str | Path) -> ParserValidationResult:
    db_path = Path(path)
    if not db_path.exists():
        return ParserValidationResult.fail(f"Database file not found: {db_path}")
    if is_encrypted_signal_db(db_path):
        return ParserValidationResult.fail(
            "Database appears encrypted; Signal decryption is not supported in this phase"
        )

    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        return ParserValidationResult.fail(f"Cannot open database: {exc}")

    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()
        if not integrity or integrity[0] != "ok":
            return ParserValidationResult.fail(f"Database integrity check failed: {integrity}")

        user_version_row = conn.execute("PRAGMA user_version").fetchone()
        schema_version = int(user_version_row[0]) if user_version_row else 0
        if schema_version > SUPPORTED_USER_VERSION_MAX:
            return ParserValidationResult.fail(
                f"Unsupported Signal schema user_version={schema_version} (max {SUPPORTED_USER_VERSION_MAX})"
            )

        messages_table = _pick_table(conn, MESSAGE_TABLE_ALIASES)
        if not messages_table:
            missing = list(MESSAGE_TABLE_ALIASES)
            return ParserValidationResult.fail(
                f"Missing required message table; expected one of: {', '.join(missing)}"
            )

        warnings: List[str] = []
        existing_tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        missing_optional = [table for table in OPTIONAL_SIGNAL_TABLES if table not in existing_tables]
        if missing_optional:
            warnings.append(f"Optional tables not present: {', '.join(missing_optional)}")

        return ParserValidationResult.ok(schema_version=schema_version, warnings=warnings)
    except sqlite3.Error as exc:
        return ParserValidationResult.fail(f"Database validation failed: {exc}")
    finally:
        conn.close()


class SignalDatabaseReader:
    """Read-only Signal database accessor with dynamic schema detection."""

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
        self._recipient_cache: Dict[int, SignalRecipientRow] = {}
        self._attachment_cache: Dict[int, Dict[str, Any]] = {}
        self._location_cache: Dict[int, Dict[str, Any]] = {}
        self._reaction_cache: Dict[int, List[Tuple[int, str, Optional[int]]]] = {}

    def __enter__(self) -> "SignalDatabaseReader":
        self._conn = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True)
        self._conn.row_factory = sqlite3.Row
        try:
            version_row = self._conn.execute("PRAGMA user_version").fetchone()
            self.schema_version = int(version_row[0]) if version_row else 0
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
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def _existing_tables(self) -> Set[str]:
        assert self._conn is not None
        return {row[0] for row in self._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

    def _load_optional_caches(self) -> None:
        assert self._conn is not None
        if "attachment" in self._existing_tables():
            for row in self._conn.execute("SELECT * FROM attachment").fetchall():
                message_id = row["message_id"] if "message_id" in row.keys() else row["_id"]
                self._attachment_cache[int(message_id)] = dict(row)
        if "message_locations" in self._existing_tables():
            for row in self._conn.execute("SELECT * FROM message_locations").fetchall():
                mid = int(row["message_id"])
                self._location_cache[mid] = dict(row)
        if "message_reactions" in self._existing_tables():
            for row in self._conn.execute("SELECT * FROM message_reactions").fetchall():
                mid = int(row["message_id"])
                author = int(row["author_id"]) if "author_id" in row.keys() else int(row["recipient_id"])
                reaction = str(row["emoji"] if "emoji" in row.keys() else row["reaction"])
                date_sent = row["date_sent"] if "date_sent" in row.keys() else None
                self._reaction_cache.setdefault(mid, []).append((author, reaction, date_sent))

    def iter_threads(self) -> Iterator[SignalThreadRow]:
        assert self._conn is not None and self.messages_table
        if self.threads_table:
            id_col = _pick_column(self._thread_columns, "_id", "id", "thread_id")
            recipient_col = _pick_column(self._thread_columns, "recipient_id", "address")
            group_col = _pick_column(self._thread_columns, "group_id")
            title_col = _pick_column(self._thread_columns, "title", "name")
            date_col = _pick_column(self._thread_columns, "date", "created_at")
            unread_col = _pick_column(self._thread_columns, "unread_count", "unread")
            if id_col:
                for row in self._conn.execute(f"SELECT * FROM {self.threads_table}"):
                    group_id = int(row[group_col]) if group_col and row[group_col] is not None else None
                    yield SignalThreadRow(
                        thread_id=int(row[id_col]),
                        recipient_id=int(row[recipient_col]) if recipient_col and row[recipient_col] is not None else None,
                        group_id=group_id,
                        title=row[title_col] if title_col else None,
                        date=row[date_col] if date_col else None,
                        unread_count=row[unread_col] if unread_col else None,
                        is_group=group_id is not None,
                    )
                return

        thread_col = _pick_column(self._message_columns, "thread_id", "thread")
        if not thread_col:
            self.warnings.append("Cannot enumerate threads; missing thread_id column on message table")
            return
        for (thread_id,) in self._conn.execute(
            f"SELECT DISTINCT {thread_col} FROM {self.messages_table} ORDER BY {thread_col}"
        ):
            yield SignalThreadRow(thread_id=int(thread_id))

    def recipient_for_id(self, recipient_id: Optional[int]) -> Optional[SignalRecipientRow]:
        if recipient_id is None:
            return None
        if recipient_id in self._recipient_cache:
            return self._recipient_cache[recipient_id]
        assert self._conn is not None
        if not self.recipients_table:
            return None
        id_col = _pick_column(self._recipient_columns, "_id", "id", "recipient_id")
        if not id_col:
            return None
        row = self._conn.execute(
            f"SELECT * FROM {self.recipients_table} WHERE {id_col} = ? LIMIT 1",
            (recipient_id,),
        ).fetchone()
        if not row:
            return None
        group_col = _pick_column(self._recipient_columns, "group_id")
        recipient = SignalRecipientRow(
            recipient_id=int(row[id_col]),
            e164=row["e164"] if "e164" in row.keys() else None,
            username=row["username"] if "username" in row.keys() else None,
            profile_name=row["profile_name"] if "profile_name" in row.keys() else None,
            group_id=int(row[group_col]) if group_col and row[group_col] is not None else None,
            avatar=row["avatar"] if "avatar" in row.keys() else None,
            is_group=bool(row[group_col]) if group_col and row[group_col] is not None else False,
        )
        self._recipient_cache[recipient_id] = recipient
        return recipient

    def iter_participants(self, group_id: int) -> Iterator[SignalParticipantRow]:
        assert self._conn is not None
        if not self.participants_table:
            return iter(())
        group_col = _pick_column(self._participant_columns, "group_id", "gid")
        recipient_col = _pick_column(self._participant_columns, "recipient_id", "member_id")
        admin_col = _pick_column(self._participant_columns, "admin", "is_admin")
        joined_col = _pick_column(self._participant_columns, "joined_date", "date")
        left_col = _pick_column(self._participant_columns, "left_date")
        if not group_col or not recipient_col:
            return iter(())
        for row in self._conn.execute(f"SELECT * FROM {self.participants_table} WHERE {group_col} = ?", (group_id,)):
            recipient_id = int(row[recipient_col])
            recipient = self.recipient_for_id(recipient_id)
            display_name = recipient.profile_name if recipient else None
            username = recipient.username if recipient else None
            yield SignalParticipantRow(
                group_id=group_id,
                recipient_id=recipient_id,
                is_admin=bool(row[admin_col]) if admin_col else False,
                joined_date=row[joined_col] if joined_col else None,
                left_date=row[left_col] if left_col else None,
                display_name=display_name,
                username=username,
            )

    def iter_messages_for_thread(self, thread: SignalThreadRow) -> Iterator[SignalMessageRow]:
        assert self._conn is not None and self.messages_table
        id_col = _pick_column(self._message_columns, "_id", "id", "message_id")
        thread_col = _pick_column(self._message_columns, "thread_id", "thread")
        recipient_col = _pick_column(self._message_columns, "recipient_id", "address")
        sent_col = _pick_column(self._message_columns, "date_sent", "date", "timestamp")
        recv_col = _pick_column(self._message_columns, "date_received", "received_timestamp")
        body_col = _pick_column(self._message_columns, "body", "message", "data")
        type_col = _pick_column(self._message_columns, "type", "msg_type")
        out_col = _pick_column(self._message_columns, "outgoing", "out", "from_me")
        read_col = _pick_column(self._message_columns, "read", "read_state")
        reply_col = _pick_column(self._message_columns, "quote_id", "reply_to", "reply_to_id")
        edit_col = _pick_column(self._message_columns, "edit_timestamp", "edit_date")
        fwd_col = _pick_column(self._message_columns, "forward_owner", "forwarded_from")
        expire_col = _pick_column(self._message_columns, "expires_in", "expire_timer")
        if not id_col or not thread_col:
            self.warnings.append(f"Cannot read messages for thread {thread.thread_id}")
            return

        query = f"SELECT * FROM {self.messages_table} WHERE {thread_col} = ? ORDER BY {sent_col or id_col}"
        for row in self._conn.execute(query, (thread.thread_id,)):
            message_id = int(row[id_col])
            type_code = int(row[type_col]) if type_col and row[type_col] is not None else 0
            attachment = self._attachment_cache.get(message_id, {})
            location = self._location_cache.get(message_id, {})
            yield SignalMessageRow(
                message_id=message_id,
                thread_id=thread.thread_id,
                recipient_id=int(row[recipient_col]) if recipient_col and row[recipient_col] is not None else None,
                date_sent=row[sent_col] if sent_col else None,
                date_received=row[recv_col] if recv_col else None,
                body=row[body_col] if body_col else None,
                type_code=type_code,
                from_me=bool(row[out_col]) if out_col else False,
                read_state=int(row[read_col]) if read_col and row[read_col] is not None else None,
                reply_to_id=int(row[reply_col]) if reply_col and row[reply_col] is not None else None,
                edit_timestamp=int(row[edit_col]) if edit_col and row[edit_col] not in (None, 0) else None,
                forward_owner=row[fwd_col] if fwd_col else None,
                expires_in=int(row[expire_col]) if expire_col and row[expire_col] is not None else None,
                media_name=attachment.get("file_name"),
                media_mime_type=attachment.get("content_type") or attachment.get("mime_type"),
                media_size=attachment.get("size"),
                media_duration=attachment.get("duration"),
                latitude=location.get("latitude"),
                longitude=location.get("longitude"),
                location_address=location.get("address"),
                reactions=list(self._reaction_cache.get(message_id, [])),
            )

    def reply_external_id(self, reply_to_id: Optional[int]) -> Optional[str]:
        if reply_to_id is None:
            return None
        return f"sig-msg-{reply_to_id}"

    def map_message_type(self, row: SignalMessageRow) -> str:
        if row.latitude is not None and row.longitude is not None:
            return "location"
        return map_message_type(row.type_code, mime_type=row.media_mime_type)

    def iter_call_log(self) -> Iterator[SignalCallRow]:
        assert self._conn is not None
        if "calls" not in self._existing_tables():
            return iter(())
        for row in self._conn.execute("SELECT * FROM calls"):
            keys = row.keys()
            yield SignalCallRow(
                call_id=int(row["_id"] if "_id" in keys else row["call_id"]),
                thread_id=int(row["thread_id"]),
                date=row["date"] if "date" in keys else None,
                duration=row["duration"] if "duration" in keys else None,
                video=bool(row["video"]) if "video" in keys else False,
                missed=bool(row["missed"]) if "missed" in keys else False,
                outgoing=bool(row["direction"]) if "direction" in keys else (bool(row["outgoing"]) if "outgoing" in keys else False),
            )
