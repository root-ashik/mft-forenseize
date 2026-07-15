"""Read-only access to an acquired WhatsApp ``msgstore.db`` copy.

SQL is confined to this module. :class:`~core.messaging.parsers.whatsapp_parser.WhatsAppParser`
maps rows into framework models; it never executes SQL directly.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from core.messaging.errors import (
    CorruptedDatabaseError,
    EncryptedDatabaseError,
    ParserValidationResult,
    UnsupportedSchemaError,
)
from core.messaging.parsers.whatsapp_schema import (
    CALL_RESULT_ANSWERED,
    CALL_RESULT_MISSED,
    OPTIONAL_WHATSAPP_TABLES,
    map_media_wa_type,
)

SQLITE_HEADER = b"SQLite format 3\x00"
REQUIRED_TABLES = ("message",)
SUPPORTED_USER_VERSION_MAX = 50


@dataclass
class WhatsAppJidProfile:
    jid: str
    user: Optional[str] = None
    push_name: Optional[str] = None
    display_name: Optional[str] = None


@dataclass
class WhatsAppChatRow:
    chat_id: int
    jid: str
    subject: Optional[str]
    created_timestamp: Optional[int]
    is_group: bool
    description: Optional[str] = None
    archived: bool = False
    pinned: bool = False
    muted: bool = False
    unread_count: Optional[int] = None
    last_activity: Optional[int] = None
    last_message_preview: Optional[str] = None
    last_sender_jid: Optional[str] = None
    group_creator_jid: Optional[str] = None
    invite_link: Optional[str] = None
    is_community: bool = False
    parent_community_jid: Optional[str] = None


@dataclass
class WhatsAppMessageRow:
    message_id: int
    chat_id: Optional[int]
    remote_jid: Optional[str]
    from_me: bool
    body: Optional[str]
    timestamp_raw: Optional[int]
    media_wa_type: int
    media_name: Optional[str]
    media_mime_type: Optional[str]
    media_caption: Optional[str]
    latitude: Optional[float]
    longitude: Optional[float]
    quote_row_id: Optional[int]
    forwarded: bool
    status: Optional[int]
    sender_jid: Optional[str] = None
    edited: bool = False
    deleted: bool = False
    starred: bool = False
    frequently_forwarded: bool = False
    view_once: bool = False
    ephemeral: bool = False
    disappearing_timer: Optional[int] = None
    received_timestamp: Optional[int] = None
    sent_timestamp: Optional[int] = None
    read_timestamp: Optional[int] = None
    delivered_timestamp: Optional[int] = None
    media_duration: Optional[int] = None
    media_size: Optional[int] = None
    media_width: Optional[int] = None
    media_height: Optional[int] = None
    thumb_image: Optional[str] = None
    place_name: Optional[str] = None
    address: Optional[str] = None
    location_accuracy: Optional[float] = None
    vcard_data: Optional[str] = None
    contact_name: Optional[str] = None
    contact_phone: Optional[str] = None
    contact_organization: Optional[str] = None
    contact_email: Optional[str] = None
    poll_question: Optional[str] = None
    poll_options: List[str] = field(default_factory=list)
    poll_votes: Dict[str, int] = field(default_factory=dict)


@dataclass
class WhatsAppParticipantRow:
    group_jid: str
    participant_jid: str
    is_admin: bool
    join_time: Optional[int] = None
    leave_time: Optional[int] = None
    push_name: Optional[str] = None
    display_name: Optional[str] = None


@dataclass
class WhatsAppReactionRow:
    message_id: int
    reactor_jid: str
    reaction: str
    timestamp_raw: Optional[int] = None


@dataclass
class WhatsAppCallRow:
    call_id: int
    jid: str
    from_me: bool
    timestamp_raw: Optional[int]
    video_call: bool
    duration_seconds: Optional[int]
    call_result: Optional[int] = None

    @property
    def is_missed(self) -> bool:
        if self.duration_seconds in (None, 0) and not self.from_me:
            return True
        return self.call_result in CALL_RESULT_MISSED

    @property
    def is_answered(self) -> bool:
        if self.duration_seconds and self.duration_seconds > 0:
            return True
        return self.call_result in CALL_RESULT_ANSWERED


def is_encrypted_whatsapp_db(path: Path) -> bool:
    try:
        header = path.read_bytes()[:16]
    except OSError:
        return False
    if header.startswith(SQLITE_HEADER):
        return False
    name = path.name.lower()
    return "crypt" in name or not header.startswith(b"SQLite")


def validate_whatsapp_database(path: str | Path) -> ParserValidationResult:
    db_path = Path(path)
    if not db_path.exists():
        return ParserValidationResult.fail(f"Database file not found: {db_path}")
    if is_encrypted_whatsapp_db(db_path):
        return ParserValidationResult.fail(
            "Database appears encrypted; decryption is not supported in this phase"
        )

    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        return ParserValidationResult.fail(f"Cannot open database: {exc}")

    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()
        if not integrity or integrity[0] != "ok":
            return ParserValidationResult.fail(f"Database integrity check failed: {integrity}")

        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        missing_required = [table for table in REQUIRED_TABLES if table not in tables]
        if missing_required:
            return ParserValidationResult.fail(
                f"Missing required tables: {', '.join(missing_required)}",
            )

        schema_version = conn.execute("PRAGMA user_version").fetchone()[0]
        warnings: List[str] = []
        if schema_version > SUPPORTED_USER_VERSION_MAX:
            warnings.append(
                f"Schema user_version {schema_version} exceeds tested maximum {SUPPORTED_USER_VERSION_MAX}"
            )

        missing_optional = [table for table in OPTIONAL_WHATSAPP_TABLES if table not in tables]
        if missing_optional:
            warnings.append(f"Optional tables unavailable: {', '.join(missing_optional)}")

        if "chat" not in tables and "jid" not in tables:
            return ParserValidationResult.fail(
                "Database lacks both chat and jid tables; cannot resolve conversations"
            )

        return ParserValidationResult.ok(schema_version=schema_version, warnings=warnings)
    except sqlite3.Error as exc:
        return ParserValidationResult.fail(f"Database validation error: {exc}")
    finally:
        conn.close()


def normalize_timestamp(raw: Optional[int]) -> str:
    if raw is None:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    value = int(raw)
    if value > 1_000_000_000_000:
        value //= 1000
    return datetime.fromtimestamp(value, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def jid_to_profile_id(jid: Optional[str]) -> Optional[str]:
    if not jid:
        return None
    return jid.split("@", 1)[0]


def jid_is_group(jid: Optional[str]) -> bool:
    return bool(jid and jid.endswith("@g.us"))


def jid_is_community(jid: Optional[str]) -> bool:
    return bool(jid and ("@g.us" in jid or "@newsletter" in jid) and "community" in (jid or "").lower())


class WhatsAppDatabaseReader:
    """Reads conversations and messages from one acquired WhatsApp database file."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        validation = validate_whatsapp_database(self.path)
        if not validation.is_valid:
            if "encrypted" in " ".join(validation.errors).lower():
                raise EncryptedDatabaseError("; ".join(validation.errors))
            if validation.missing_tables:
                raise UnsupportedSchemaError(
                    "; ".join(validation.errors),
                    schema_version=validation.schema_version,
                    missing_tables=validation.missing_tables,
                )
            if "integrity" in " ".join(validation.errors).lower() or "open" in " ".join(validation.errors).lower():
                raise CorruptedDatabaseError("; ".join(validation.errors))
            raise UnsupportedSchemaError("; ".join(validation.errors), schema_version=validation.schema_version)
        self._validation = validation
        self._conn = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True)
        self._conn.row_factory = sqlite3.Row
        self._tables = self._load_tables()
        self._message_columns = self._column_names("message")
        self._chat_columns = self._column_names("chat") if "chat" in self._tables else set()
        self._jid_columns = self._column_names("jid") if "jid" in self._tables else set()
        self._jid_profiles = self.load_jid_profiles()
        self._reactions_by_message = self.load_reactions_by_message()
        self._polls_by_message = self.load_polls_by_message()
        self._revoked_message_ids = self.load_revoked_message_ids()
        self._media_by_message = self.load_message_media_map()

    def load_message_media_map(self) -> Dict[int, Dict[str, Optional[str]]]:
        """Map message row id -> media path/mime from ``message_media`` table."""
        if "message_media" not in self._tables:
            return {}
        columns = self._column_names("message_media")
        key_col = next((c for c in ("message_row_id", "message_id", "msg_id") if c in columns), None)
        if not key_col:
            return {}
        path_columns = [c for c in ("file_path", "media_path", "path", "file_name", "name") if c in columns]
        mime_col = next((c for c in ("mime_type", "mimetype") if c in columns), None)
        if not path_columns:
            return {}
        path_expr = path_columns[0] if len(path_columns) == 1 else f"COALESCE({', '.join(f'mm.{c}' for c in path_columns)})"
        select_parts = [f"mm.{key_col} AS message_id", f"{path_expr} AS media_path"]
        if mime_col:
            select_parts.append(f"mm.{mime_col} AS mime_type")
        query = f"SELECT {', '.join(select_parts)} FROM message_media mm WHERE mm.{key_col} IS NOT NULL"
        mapping: Dict[int, Dict[str, Optional[str]]] = {}
        try:
            for row in self._conn.execute(query).fetchall():
                message_id = int(row["message_id"])
                mapping[message_id] = {
                    "media_path": row["media_path"],
                    "mime_type": row["mime_type"] if "mime_type" in row.keys() else None,
                }
        except sqlite3.Error:
            return {}
        return mapping

    @property
    def schema_version(self) -> Optional[int]:
        return self._validation.schema_version

    @property
    def warnings(self) -> List[str]:
        return list(self._validation.warnings)

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "WhatsAppDatabaseReader":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _load_tables(self) -> Set[str]:
        rows = self._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        return {row[0] for row in rows}

    def _column_names(self, table: str) -> Set[str]:
        if table not in self._tables:
            return set()
        rows = self._conn.execute(f"PRAGMA table_info({table})").fetchall()
        return {row[1] for row in rows}

    def _optional_select(self, table: str, column: str, default: str = "NULL") -> str:
        if column in self._column_names(table):
            return f"{table}.{column}"
        return default

    def _bool_column(self, table: str, column: str, default: str = "0") -> str:
        if column in self._column_names(table):
            return f"COALESCE({table}.{column}, 0)"
        return default

    def _message_body_expression(self, table: str = "message") -> str:
        """Return a SQL expression for message text across schema versions."""
        candidates = [
            column
            for column in ("data", "text_data", "message_text", "body")
            if column in self._column_names(table)
        ]
        if not candidates:
            return "NULL"
        if len(candidates) == 1:
            return f"{table}.{candidates[0]}"
        parts = ", ".join(f"{table}.{column}" for column in candidates)
        return f"COALESCE({parts})"

    def _media_wa_type_expression(self, table: str = "message") -> str:
        """Return a SQL expression for message media/type across schema versions."""
        candidates = [
            column
            for column in ("media_wa_type", "message_type")
            if column in self._column_names(table)
        ]
        if not candidates:
            return "0"
        if len(candidates) == 1:
            return f"COALESCE({table}.{candidates[0]}, 0)"
        parts = ", ".join(f"{table}.{column}" for column in candidates)
        return f"COALESCE({parts}, 0)"

    def _jid_table_value_sql(self, alias: str = "jid") -> Optional[str]:
        columns = self._column_names(alias) if alias in self._tables else set()
        if "raw_string" in columns:
            return f"{alias}.raw_string"
        if "user" in columns and "server" in columns:
            return f"{alias}.user || '@' || {alias}.server"
        if "user" in columns:
            return f"{alias}.user"
        return None

    def _chat_from_clause_and_jid_sql(self) -> Optional[tuple[str, str]]:
        """Return (jid_sql_expression, from_clause) for listing chats."""
        if "jid_row_id" in self._chat_columns and "jid" in self._tables:
            jid_expr = self._jid_table_value_sql("jid")
            if jid_expr:
                return jid_expr, "FROM chat LEFT JOIN jid ON chat.jid_row_id = jid._id"
        if "jid" in self._chat_columns:
            return "chat.jid", "FROM chat"
        if "chat_jid" in self._chat_columns:
            return "chat.chat_jid", "FROM chat"
        return None

    def load_jid_profiles(self) -> Dict[str, WhatsAppJidProfile]:
        if "jid" not in self._tables:
            return {}
        display_col = "display_name" if "display_name" in self._jid_columns else None
        push_col = "push_name" if "push_name" in self._jid_columns else None
        user_col = "user" if "user" in self._jid_columns else None
        server_col = "server" if "server" in self._jid_columns else None
        select = ["_id"]
        if user_col and server_col:
            select.append(f"{user_col} || '@' || {server_col} AS jid")
        elif "raw_string" in self._jid_columns:
            select.append("raw_string AS jid")
        else:
            return {}
        if display_col:
            select.append(f"{display_col} AS display_name")
        if push_col:
            select.append(f"{push_col} AS push_name")
        if user_col:
            select.append(f"{user_col} AS user")
        query = f"SELECT {', '.join(select)} FROM jid"
        profiles: Dict[str, WhatsAppJidProfile] = {}
        try:
            for row in self._conn.execute(query).fetchall():
                jid = row["jid"]
                if not jid:
                    continue
                profiles[jid] = WhatsAppJidProfile(
                    jid=jid,
                    user=row["user"] if "user" in row.keys() else jid_to_profile_id(jid),
                    push_name=row["push_name"] if "push_name" in row.keys() else None,
                    display_name=row["display_name"] if "display_name" in row.keys() else None,
                )
        except sqlite3.Error:
            return {}
        return profiles

    def profile_for_jid(self, jid: Optional[str]) -> Optional[WhatsAppJidProfile]:
        if not jid:
            return None
        return self._jid_profiles.get(jid)

    def load_reactions_by_message(self) -> Dict[int, List[WhatsAppReactionRow]]:
        table = None
        for candidate in ("message_reactions", "message_reaction", "reactions"):
            if candidate in self._tables:
                table = candidate
                break
        if table is None:
            return {}
        columns = self._column_names(table)
        message_col = "message_row_id" if "message_row_id" in columns else ("message_id" if "message_id" in columns else None)
        reaction_col = "reaction" if "reaction" in columns else ("emoji" if "emoji" in columns else None)
        sender_col = None
        for candidate in ("sender_jid", "reactor_jid", "jid"):
            if candidate in columns:
                sender_col = candidate
                break
        timestamp_col = "timestamp" if "timestamp" in columns else None
        if not message_col or not reaction_col or not sender_col:
            return {}
        select = [
            f"{message_col} AS message_id",
            f"{sender_col} AS reactor_jid",
            f"{reaction_col} AS reaction",
        ]
        if timestamp_col:
            select.append(f"{timestamp_col} AS timestamp_raw")
        query = f"SELECT {', '.join(select)} FROM {table}"
        grouped: Dict[int, List[WhatsAppReactionRow]] = {}
        try:
            for row in self._conn.execute(query).fetchall():
                message_id = int(row["message_id"])
                grouped.setdefault(message_id, []).append(
                    WhatsAppReactionRow(
                        message_id=message_id,
                        reactor_jid=row["reactor_jid"],
                        reaction=row["reaction"],
                        timestamp_raw=row["timestamp_raw"] if "timestamp_raw" in row.keys() else None,
                    )
                )
        except sqlite3.Error:
            return {}
        return grouped

    def load_polls_by_message(self) -> Dict[int, Dict[str, Any]]:
        if "message_poll" not in self._tables:
            return {}
        columns = self._column_names("message_poll")
        message_col = "message_row_id" if "message_row_id" in columns else "message_id"
        question_col = "name" if "name" in columns else ("question" if "question" in columns else None)
        if not question_col:
            return {}
        polls: Dict[int, Dict[str, Any]] = {}
        try:
            rows = self._conn.execute(
                f"SELECT {message_col} AS message_id, {question_col} AS question FROM message_poll"
            ).fetchall()
            for row in rows:
                message_id = int(row["message_id"])
                poll = {"question": row["question"], "options": [], "votes": {}}
                if "message_poll_option" in self._tables:
                    opt_cols = self._column_names("message_poll_option")
                    opt_message_col = "message_row_id" if "message_row_id" in opt_cols else "message_id"
                    opt_text_col = "option_text" if "option_text" in opt_cols else ("name" if "name" in opt_cols else None)
                    vote_col = "vote_count" if "vote_count" in opt_cols else None
                    if opt_text_col:
                        option_query = f"""
                            SELECT {opt_text_col} AS option_text
                            {f", {vote_col} AS vote_count" if vote_col else ""}
                            FROM message_poll_option
                            WHERE {opt_message_col} = ?
                        """
                        for opt in self._conn.execute(option_query, (message_id,)).fetchall():
                            poll["options"].append(opt["option_text"])
                            if vote_col and opt["vote_count"] is not None:
                                poll["votes"][opt["option_text"]] = int(opt["vote_count"])
                polls[message_id] = poll
        except sqlite3.Error:
            return {}
        return polls

    def iter_chats(self) -> List[WhatsAppChatRow]:
        if "chat" not in self._tables:
            return self._chats_from_messages()

        archived_expr = self._bool_column("chat", "archived")
        pinned_expr = self._bool_column("chat", "pinned")
        muted_expr = self._bool_column("chat", "muted")
        unread_expr = self._optional_select("chat", "unseen_message_count", "NULL")
        sort_expr = self._optional_select("chat", "sort_timestamp", self._optional_select("chat", "last_message_table_id", "NULL"))
        desc_expr = self._optional_select("chat", "description", "NULL")
        owner_expr = self._optional_select("chat", "owner", "NULL")
        invite_expr = self._optional_select("chat", "invite_code", "NULL")
        community_expr = self._bool_column("chat", "is_community", "0")
        parent_expr = self._optional_select("chat", "parent_group_jid", "NULL")

        chat_source = self._chat_from_clause_and_jid_sql()
        if chat_source is None:
            return self._chats_from_messages()

        jid_expr, from_clause = chat_source
        query = f"""
                SELECT chat._id AS chat_id,
                       {jid_expr} AS jid,
                       {self._optional_select("chat", "subject", "NULL")} AS subject,
                       {self._optional_select("chat", "created_timestamp", "NULL")} AS created_timestamp,
                       {desc_expr} AS description,
                       {archived_expr} AS archived,
                       {pinned_expr} AS pinned,
                       {muted_expr} AS muted,
                       {unread_expr} AS unread_count,
                       {sort_expr} AS last_activity,
                       {owner_expr} AS group_creator_jid,
                       {invite_expr} AS invite_link,
                       {community_expr} AS is_community,
                       {parent_expr} AS parent_community_jid
                {from_clause}
            """

        try:
            rows = self._conn.execute(query).fetchall()
        except sqlite3.Error:
            return self._chats_from_messages()
        chats: List[WhatsAppChatRow] = []
        for row in rows:
            jid = row["jid"]
            if not jid:
                continue
            preview, sender = self._last_message_preview(int(row["chat_id"]))
            chats.append(
                WhatsAppChatRow(
                    chat_id=int(row["chat_id"]),
                    jid=jid,
                    subject=row["subject"],
                    created_timestamp=row["created_timestamp"],
                    is_group=jid_is_group(jid),
                    description=row["description"] if "description" in row.keys() else None,
                    archived=bool(row["archived"]),
                    pinned=bool(row["pinned"]),
                    muted=bool(row["muted"]),
                    unread_count=row["unread_count"] if "unread_count" in row.keys() else None,
                    last_activity=row["last_activity"] if "last_activity" in row.keys() else None,
                    last_message_preview=preview,
                    last_sender_jid=sender,
                    group_creator_jid=row["group_creator_jid"] if "group_creator_jid" in row.keys() else None,
                    invite_link=row["invite_link"] if "invite_link" in row.keys() else None,
                    is_community=bool(row["is_community"]) if "is_community" in row.keys() else False,
                    parent_community_jid=row["parent_community_jid"] if "parent_community_jid" in row.keys() else None,
                )
            )
        return chats

    def _last_message_preview(self, chat_id: int) -> tuple[Optional[str], Optional[str]]:
        if "chat_row_id" not in self._message_columns:
            return None, None
        sender_col = "remote_resource" if "remote_resource" in self._message_columns else None
        sender_select = f", {sender_col} AS sender_jid" if sender_col else ""
        body_expr = self._message_body_expression()
        caption_expr = self._optional_select("message", "media_caption", "NULL")
        try:
            row = self._conn.execute(
                f"""
                SELECT {body_expr} AS body, {caption_expr} AS media_caption{sender_select}
                FROM message
                WHERE chat_row_id = ?
                ORDER BY timestamp DESC, _id DESC
                LIMIT 1
                """,
                (chat_id,),
            ).fetchone()
        except sqlite3.Error:
            return None, None
        if not row:
            return None, None
        preview = row["media_caption"] or row["body"]
        sender = row["sender_jid"] if sender_col else None
        return preview, sender

    def _chats_from_messages(self) -> List[WhatsAppChatRow]:
        jid_column = "key_remote_jid" if "key_remote_jid" in self._message_columns else None
        chat_column = "chat_row_id" if "chat_row_id" in self._message_columns else None
        if not jid_column and not chat_column:
            return []

        if jid_column:
            query = f"""
                SELECT ROW_NUMBER() OVER (ORDER BY {jid_column}) AS chat_id,
                       {jid_column} AS jid,
                       NULL AS subject,
                       MIN(timestamp) AS created_timestamp
                FROM message
                WHERE {jid_column} IS NOT NULL
                GROUP BY {jid_column}
            """
        else:
            query = f"""
                SELECT {chat_column} AS chat_id,
                       {chat_column} AS jid,
                       NULL AS subject,
                       MIN(timestamp) AS created_timestamp
                FROM message
                GROUP BY {chat_column}
            """
        rows = self._conn.execute(query).fetchall()
        chats: List[WhatsAppChatRow] = []
        for row in rows:
            jid = str(row["jid"])
            chats.append(
                WhatsAppChatRow(
                    chat_id=int(row["chat_id"]),
                    jid=jid,
                    subject=row["subject"],
                    created_timestamp=row["created_timestamp"],
                    is_group=jid_is_group(jid),
                )
            )
        return chats

    def iter_messages_for_chat(self, chat: WhatsAppChatRow) -> List[WhatsAppMessageRow]:
        filters: List[str] = []
        params: List[Any] = []
        if "chat_row_id" in self._message_columns:
            filters.append("chat_row_id = ?")
            params.append(chat.chat_id)
        if "key_remote_jid" in self._message_columns:
            filters.append("key_remote_jid = ?")
            params.append(chat.jid)
        if not filters:
            return []

        where_clause = " AND ".join(filters)
        from_me_column = (
            "key_from_me"
            if "key_from_me" in self._message_columns
            else ("from_me" if "from_me" in self._message_columns else "0")
        )
        select_parts = [
            "_id AS message_id",
            self._optional_select("message", "chat_row_id", "NULL") + " AS chat_id",
            self._optional_select("message", "key_remote_jid", "NULL") + " AS remote_jid",
            f"COALESCE({from_me_column}, 0) AS from_me",
            self._message_body_expression() + " AS body",
            "timestamp AS timestamp_raw",
            self._media_wa_type_expression() + " AS media_wa_type",
            self._optional_select("message", "media_name", "NULL") + " AS media_name",
            self._optional_select("message", "media_mime_type", "NULL") + " AS media_mime_type",
            self._optional_select("message", "media_caption", "NULL") + " AS media_caption",
            self._optional_select("message", "latitude", "NULL") + " AS latitude",
            self._optional_select("message", "longitude", "NULL") + " AS longitude",
            self._optional_select("message", "quoted_row_id", "NULL") + " AS quote_row_id",
            self._bool_column("message", "forwarded") + " AS forwarded",
            self._optional_select("message", "status", "NULL") + " AS status",
            self._optional_select("message", "remote_resource", "NULL") + " AS sender_jid",
            self._bool_column("message", "starred") + " AS starred",
            self._bool_column("message", "edited") + " AS edited",
            self._bool_column("message", "forwarded_score", "0") + " AS forwarded_score",
            self._bool_column("message", "view_once", "0") + " AS view_once",
            self._bool_column("message", "ephemeral", "0") + " AS ephemeral",
            self._optional_select("message", "expire_timestamp", "NULL") + " AS disappearing_timer",
            self._optional_select("message", "received_timestamp", "NULL") + " AS received_timestamp",
            self._optional_select("message", "receipt_server_timestamp", "NULL") + " AS sent_timestamp",
            self._optional_select("message", "receipt_device_timestamp", "NULL") + " AS delivered_timestamp",
            self._optional_select("message", "read_timestamp", "NULL") + " AS read_timestamp",
            self._optional_select("message", "media_duration", "NULL") + " AS media_duration",
            self._optional_select("message", "media_file_length", "NULL") + " AS media_size",
            self._optional_select("message", "media_width", "NULL") + " AS media_width",
            self._optional_select("message", "media_height", "NULL") + " AS media_height",
            self._optional_select("message", "thumb_image", "NULL") + " AS thumb_image",
            self._optional_select("message", "location_details", "NULL") + " AS place_name",
            self._optional_select("message", "address", "NULL") + " AS address",
            self._optional_select("message", "accuracy", "NULL") + " AS location_accuracy",
            self._optional_select("message", "vcard", "NULL") + " AS vcard_data",
        ]
        query = f"""
            SELECT {", ".join(select_parts)}
            FROM message
            WHERE ({where_clause})
            ORDER BY timestamp ASC, _id ASC
        """
        rows = self._conn.execute(query, tuple(params)).fetchall()
        messages: List[WhatsAppMessageRow] = []
        for row in rows:
            try:
                message_id = int(row["message_id"])
                poll = self._polls_by_message.get(message_id, {})
                reactions = self._reactions_by_message.get(message_id, [])
                contact_fields = self._parse_contact_fields(row["vcard_data"] if "vcard_data" in row.keys() else None)
                media_info = self._media_by_message.get(message_id, {})
                media_name = row["media_name"] or media_info.get("media_path")
                if media_name and ("/" in str(media_name) or "\\" in str(media_name)):
                    media_name = Path(str(media_name).replace("\\", "/")).name
                media_mime = row["media_mime_type"] or media_info.get("mime_type")
                messages.append(
                    WhatsAppMessageRow(
                        message_id=message_id,
                        chat_id=row["chat_id"],
                        remote_jid=row["remote_jid"],
                        from_me=bool(row["from_me"]),
                        body=row["body"],
                        timestamp_raw=row["timestamp_raw"],
                        media_wa_type=int(row["media_wa_type"] or 0),
                        media_name=media_name,
                        media_mime_type=media_mime,
                        media_caption=row["media_caption"],
                        latitude=row["latitude"],
                        longitude=row["longitude"],
                        quote_row_id=row["quote_row_id"],
                        forwarded=bool(row["forwarded"]) or bool(row["forwarded_score"] if "forwarded_score" in row.keys() else 0),
                        status=row["status"],
                        sender_jid=row["sender_jid"],
                        edited=bool(row["edited"]) if "edited" in row.keys() else False,
                        deleted=message_id in self._revoked_message_ids,
                        starred=bool(row["starred"]) if "starred" in row.keys() else False,
                        frequently_forwarded=bool(row["forwarded_score"]) if "forwarded_score" in row.keys() else False,
                        view_once=bool(row["view_once"]) if "view_once" in row.keys() else False,
                        ephemeral=bool(row["ephemeral"]) if "ephemeral" in row.keys() else False,
                        disappearing_timer=row["disappearing_timer"] if "disappearing_timer" in row.keys() else None,
                        received_timestamp=row["received_timestamp"] if "received_timestamp" in row.keys() else None,
                        sent_timestamp=row["sent_timestamp"] if "sent_timestamp" in row.keys() else None,
                        read_timestamp=row["read_timestamp"] if "read_timestamp" in row.keys() else None,
                        delivered_timestamp=row["delivered_timestamp"] if "delivered_timestamp" in row.keys() else None,
                        media_duration=row["media_duration"] if "media_duration" in row.keys() else None,
                        media_size=row["media_size"] if "media_size" in row.keys() else None,
                        media_width=row["media_width"] if "media_width" in row.keys() else None,
                        media_height=row["media_height"] if "media_height" in row.keys() else None,
                        thumb_image=row["thumb_image"] if "thumb_image" in row.keys() else None,
                        place_name=row["place_name"] if "place_name" in row.keys() else None,
                        address=row["address"] if "address" in row.keys() else None,
                        location_accuracy=row["location_accuracy"] if "location_accuracy" in row.keys() else None,
                        vcard_data=row["vcard_data"] if "vcard_data" in row.keys() else None,
                        contact_name=contact_fields.get("name"),
                        contact_phone=contact_fields.get("phone"),
                        contact_organization=contact_fields.get("organization"),
                        contact_email=contact_fields.get("email"),
                        poll_question=poll.get("question"),
                        poll_options=list(poll.get("options") or []),
                        poll_votes=dict(poll.get("votes") or {}),
                    )
                )
                _ = reactions
            except Exception:
                continue
        return messages

    @staticmethod
    def _parse_contact_fields(vcard_data: Optional[str]) -> Dict[str, Optional[str]]:
        if not vcard_data:
            return {}
        fields: Dict[str, Optional[str]] = {}
        for line in vcard_data.splitlines():
            upper = line.upper()
            if upper.startswith("FN:"):
                fields["name"] = line.split(":", 1)[1].strip()
            elif upper.startswith("TEL"):
                fields["phone"] = line.split(":", 1)[-1].strip()
            elif upper.startswith("ORG:"):
                fields["organization"] = line.split(":", 1)[1].strip()
            elif upper.startswith("EMAIL"):
                fields["email"] = line.split(":", 1)[-1].strip()
        return fields

    def load_revoked_message_ids(self) -> Set[int]:
        """Message row ids flagged as deleted/revoked in WhatsApp metadata tables."""
        revoked: Set[int] = set()
        if "message_revoked" in self._tables:
            for row in self._conn.execute("SELECT message_row_id FROM message_revoked").fetchall():
                try:
                    revoked.add(int(row[0]))
                except (TypeError, ValueError):
                    continue
        return revoked

    def reactions_for_message(self, message_id: int) -> List[WhatsAppReactionRow]:
        return list(self._reactions_by_message.get(message_id, []))

    def iter_group_participants(self, group_jid: str) -> List[WhatsAppParticipantRow]:
        if "group_participants" not in self._tables:
            return []
        columns = self._column_names("group_participants")
        gjid_column = "gjid" if "gjid" in columns else "group_jid"
        jid_column = "jid" if "jid" in columns else "user"
        admin_column = "admin" if "admin" in columns else None
        join_column = "join_time" if "join_time" in columns else None
        leave_column = "leave_time" if "leave_time" in columns else None
        optional = []
        if join_column:
            optional.append(f"{join_column} AS join_time")
        if leave_column:
            optional.append(f"{leave_column} AS leave_time")
        optional_sql = (", " + ", ".join(optional)) if optional else ""
        query = f"""
            SELECT {gjid_column} AS group_jid,
                   {jid_column} AS participant_jid,
                   COALESCE({admin_column or '0'}, 0) AS is_admin{optional_sql}
            FROM group_participants
            WHERE {gjid_column} = ?
        """
        rows = self._conn.execute(query, (group_jid,)).fetchall()
        participants: List[WhatsAppParticipantRow] = []
        for row in rows:
            jid = row["participant_jid"]
            profile = self.profile_for_jid(jid)
            participants.append(
                WhatsAppParticipantRow(
                    group_jid=row["group_jid"],
                    participant_jid=jid,
                    is_admin=bool(row["is_admin"]),
                    join_time=row["join_time"] if "join_time" in row.keys() else None,
                    leave_time=row["leave_time"] if "leave_time" in row.keys() else None,
                    push_name=profile.push_name if profile else None,
                    display_name=profile.display_name if profile else None,
                )
            )
        return participants

    def iter_call_log(self) -> List[WhatsAppCallRow]:
        if "call_log" not in self._tables:
            return []
        columns = self._column_names("call_log")
        jid_expr = None
        for candidate in ("jid", "chat_jid", "key_remote_jid"):
            if candidate in columns:
                jid_expr = candidate
                break
        if jid_expr is None:
            return []
        video_column = "video_call" if "video_call" in columns else "0"
        duration_column = "duration" if "duration" in columns else "NULL"
        result_column = "result" if "result" in columns else "NULL"
        from_me_column = "from_me" if "from_me" in columns else "0"
        timestamp_column = "timestamp" if "timestamp" in columns else "NULL"
        query = f"""
            SELECT _id AS call_id,
                   {jid_expr} AS jid,
                   COALESCE({from_me_column}, 0) AS from_me,
                   {timestamp_column} AS timestamp_raw,
                   COALESCE({video_column}, 0) AS video_call,
                   {duration_column} AS duration_seconds,
                   {result_column} AS call_result
            FROM call_log
            ORDER BY timestamp ASC
        """
        try:
            rows = self._conn.execute(query).fetchall()
        except sqlite3.Error:
            return []
        return [
            WhatsAppCallRow(
                call_id=int(row["call_id"]),
                jid=row["jid"],
                from_me=bool(row["from_me"]),
                timestamp_raw=row["timestamp_raw"],
                video_call=bool(row["video_call"]),
                duration_seconds=row["duration_seconds"],
                call_result=row["call_result"] if "call_result" in row.keys() else None,
            )
            for row in rows
        ]

    def quote_external_id(self, quote_row_id: Optional[int]) -> Optional[str]:
        if quote_row_id is None:
            return None
        row = self._conn.execute("SELECT _id FROM message WHERE _id = ?", (quote_row_id,)).fetchone()
        if not row:
            return None
        return f"wa-msg-{quote_row_id}"

    def map_message_type(self, media_wa_type: int, *, mime_type: Optional[str] = None, view_once: bool = False) -> str:
        return map_media_wa_type(media_wa_type, mime_type=mime_type, view_once=view_once)
