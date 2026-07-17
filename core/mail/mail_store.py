"""Case-local mail index (separate from main evidence schema)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.mail.models import MailAttachmentRecord, MailMessageRecord

_SCHEMA = """
CREATE TABLE IF NOT EXISTS mailboxes (
    mailbox_id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_number TEXT NOT NULL,
    name TEXT NOT NULL,
    folder TEXT NOT NULL DEFAULT 'Inbox',
    source_path TEXT,
    UNIQUE(case_number, name, folder)
);
CREATE TABLE IF NOT EXISTS messages (
    message_id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_number TEXT NOT NULL,
    mailbox_id INTEGER,
    message_key TEXT NOT NULL,
    folder TEXT NOT NULL DEFAULT 'Inbox',
    subject TEXT,
    sender TEXT,
    recipients_to TEXT,
    recipients_cc TEXT,
    recipients_bcc TEXT,
    date_utc TEXT,
    message_id_header TEXT,
    in_reply_to TEXT,
    references_header TEXT,
    thread_key TEXT,
    body_plain TEXT,
    body_html TEXT,
    headers_raw TEXT,
    source_path TEXT,
    source_format TEXT,
    has_attachments INTEGER DEFAULT 0,
    read_flag INTEGER DEFAULT 0,
    size_bytes INTEGER DEFAULT 0,
    sha256 TEXT,
    md5 TEXT,
    evidence_id INTEGER,
    metadata_json TEXT,
    UNIQUE(case_number, message_key)
);
CREATE TABLE IF NOT EXISTS mail_attachments (
    attachment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id INTEGER NOT NULL,
    filename TEXT,
    mime_type TEXT,
    size_bytes INTEGER,
    sha256 TEXT,
    md5 TEXT,
    local_path TEXT,
    evidence_id INTEGER,
    content_id TEXT,
    is_inline INTEGER DEFAULT 0,
    FOREIGN KEY(message_id) REFERENCES messages(message_id)
);
CREATE INDEX IF NOT EXISTS idx_messages_case_date ON messages(case_number, date_utc);
CREATE INDEX IF NOT EXISTS idx_messages_thread ON messages(case_number, thread_key);
CREATE INDEX IF NOT EXISTS idx_messages_sender ON messages(case_number, sender);
CREATE INDEX IF NOT EXISTS idx_messages_subject ON messages(case_number, subject);
"""


class MailStore:
    """SQLite mail index stored under ``cases/{case}/mail/mail_index.db``."""

    def __init__(self, case_number: str, cases_root: Optional[Path] = None) -> None:
        self.case_number = case_number
        root = cases_root or Path(__file__).resolve().parents[2] / "cases"
        self.mail_root = root / case_number / "mail"
        self.mail_root.mkdir(parents=True, exist_ok=True)
        self.db_path = self.mail_root / "mail_index.db"
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def apply_bulk_pragmas(conn: sqlite3.Connection) -> None:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA cache_size=-64000")

    def _init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(_SCHEMA)
            for statement in (
                "ALTER TABLE messages ADD COLUMN flagged INTEGER DEFAULT 0",
                "ALTER TABLE messages ADD COLUMN priority INTEGER DEFAULT 0",
            ):
                try:
                    conn.execute(statement)
                except sqlite3.OperationalError:
                    pass
            conn.commit()
        finally:
            conn.close()

    def upsert_mailbox(self, name: str, folder: str, source_path: str = "") -> int:
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO mailboxes (case_number, name, folder, source_path)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(case_number, name, folder) DO UPDATE SET source_path=excluded.source_path
                """,
                (self.case_number, name, folder, source_path),
            )
            conn.commit()
            row = conn.execute(
                "SELECT mailbox_id FROM mailboxes WHERE case_number=? AND name=? AND folder=?",
                (self.case_number, name, folder),
            ).fetchone()
            return int(row[0])
        finally:
            conn.close()

    def insert_message(
        self,
        record: MailMessageRecord,
        mailbox_id: Optional[int] = None,
        *,
        conn: Optional[sqlite3.Connection] = None,
    ) -> int:
        own_conn = conn is None
        if own_conn:
            conn = self._connect()
        try:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO messages (
                    case_number, mailbox_id, message_key, folder, subject, sender,
                    recipients_to, recipients_cc, recipients_bcc, date_utc,
                    message_id_header, in_reply_to, references_header, thread_key,
                    body_plain, body_html, headers_raw, source_path, source_format,
                    has_attachments, read_flag, size_bytes, sha256, md5, evidence_id, metadata_json,
                    flagged, priority
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    self.case_number,
                    mailbox_id,
                    record.message_key,
                    record.folder,
                    record.subject,
                    record.sender,
                    record.recipients_to,
                    record.recipients_cc,
                    record.recipients_bcc,
                    record.date_utc,
                    record.message_id,
                    record.in_reply_to,
                    record.references,
                    record.thread_key,
                    record.body_plain,
                    record.body_html,
                    record.headers_raw,
                    record.source_path,
                    record.source_format,
                    1 if record.has_attachments else 0,
                    1 if record.read_flag else 0,
                    record.size_bytes,
                    record.sha256,
                    record.md5,
                    record.evidence_id,
                    json.dumps(record.metadata or {}),
                    1 if (record.metadata or {}).get("flagged") else 0,
                    int((record.metadata or {}).get("priority") or 0),
                ),
            )
            if own_conn:
                conn.commit()
            if cursor.lastrowid:
                message_id = int(cursor.lastrowid)
            else:
                row = conn.execute(
                    "SELECT message_id FROM messages WHERE case_number=? AND message_key=?",
                    (self.case_number, record.message_key),
                ).fetchone()
                message_id = int(row[0])
            for attachment in record.attachments:
                conn.execute(
                    """
                    INSERT INTO mail_attachments (
                        message_id, filename, mime_type, size_bytes, sha256, md5,
                        local_path, evidence_id, content_id, is_inline
                    ) VALUES (?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        message_id,
                        attachment.filename,
                        attachment.mime_type,
                        attachment.size,
                        attachment.sha256,
                        attachment.md5,
                        attachment.local_path,
                        attachment.evidence_id,
                        attachment.content_id,
                        1 if attachment.is_inline else 0,
                    ),
                )
            if own_conn:
                conn.commit()
            return message_id
        finally:
            if own_conn:
                conn.close()

    def list_mailboxes(self) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT m.mailbox_id, m.name, m.folder, COUNT(msg.message_id) AS message_count
                FROM mailboxes m
                LEFT JOIN messages msg ON msg.mailbox_id = m.mailbox_id
                WHERE m.case_number = ?
                GROUP BY m.mailbox_id, m.name, m.folder
                ORDER BY m.folder, m.name
                """,
                (self.case_number,),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def count_messages(self) -> int:
        conn = self._connect()
        try:
            return int(conn.execute("SELECT COUNT(*) FROM messages WHERE case_number=?", (self.case_number,)).fetchone()[0])
        finally:
            conn.close()

    def count_by_folder(self) -> Dict[str, int]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT folder, COUNT(*) AS message_count
                FROM messages
                WHERE case_number = ?
                GROUP BY folder
                ORDER BY folder
                """,
                (self.case_number,),
            ).fetchall()
            return {str(row["folder"] or "Inbox"): int(row["message_count"]) for row in rows}
        finally:
            conn.close()

    def search_messages(
        self,
        *,
        folder: Optional[str] = None,
        query: Optional[str] = None,
        sender: Optional[str] = None,
        recipient: Optional[str] = None,
        domain: Optional[str] = None,
        message_id: Optional[str] = None,
        attachment_name: Optional[str] = None,
        has_attachment: Optional[bool] = None,
        unread_only: Optional[bool] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        priority: Optional[int] = None,
        limit: int = 200,
        offset: int = 0,
    ) -> Tuple[List[Dict[str, Any]], int]:
        clauses = ["m.case_number = ?"]
        params: List[Any] = [self.case_number]
        join_attachments = False
        if folder and folder.lower() not in {"all", "search results", "conversations"}:
            clauses.append("m.folder = ?")
            params.append(folder)
        if sender:
            clauses.append("m.sender LIKE ?")
            params.append(f"%{sender}%")
        if recipient:
            clauses.append(
                "(m.recipients_to LIKE ? OR m.recipients_cc LIKE ? OR m.recipients_bcc LIKE ?)"
            )
            like = f"%{recipient}%"
            params.extend([like, like, like])
        if domain:
            domain_like = f"%@{domain.lstrip('@')}%"
            clauses.append(
                "(m.sender LIKE ? OR m.recipients_to LIKE ? OR m.recipients_cc LIKE ? OR m.recipients_bcc LIKE ?)"
            )
            params.extend([domain_like, domain_like, domain_like, domain_like])
        if message_id:
            clauses.append("m.message_id_header LIKE ?")
            params.append(f"%{message_id}%")
        if query:
            clauses.append(
                "(m.subject LIKE ? OR m.sender LIKE ? OR m.recipients_to LIKE ? OR m.body_plain LIKE ? OR m.body_html LIKE ? OR m.message_id_header LIKE ?)"
            )
            like = f"%{query}%"
            params.extend([like, like, like, like, like, like])
        if has_attachment is True:
            clauses.append("m.has_attachments = 1")
        elif has_attachment is False:
            clauses.append("m.has_attachments = 0")
        if unread_only:
            clauses.append("m.read_flag = 0")
        if date_from:
            clauses.append("m.date_utc >= ?")
            params.append(date_from)
        if date_to:
            clauses.append("m.date_utc <= ?")
            params.append(date_to)
        if priority is not None:
            clauses.append("COALESCE(m.priority, 0) = ?")
            params.append(int(priority))
        if attachment_name:
            join_attachments = True
            clauses.append("a.filename LIKE ?")
            params.append(f"%{attachment_name}%")
        where = " AND ".join(clauses)
        join_sql = " LEFT JOIN mail_attachments a ON a.message_id = m.message_id" if join_attachments else ""
        conn = self._connect()
        try:
            total = conn.execute(
                f"SELECT COUNT(DISTINCT m.message_id) FROM messages m{join_sql} WHERE {where}",
                params,
            ).fetchone()[0]
            rows = conn.execute(
                f"""
                SELECT DISTINCT m.message_id, m.folder, m.subject, m.sender, m.recipients_to, m.date_utc,
                       m.has_attachments, m.size_bytes, m.read_flag, m.thread_key,
                       COALESCE(m.flagged, 0) AS flagged, COALESCE(m.priority, 0) AS priority
                FROM messages m{join_sql}
                WHERE {where}
                ORDER BY m.date_utc DESC
                LIMIT ? OFFSET ?
                """,
                params + [limit, offset],
            ).fetchall()
            return [dict(row) for row in rows], int(total)
        finally:
            conn.close()

    def list_conversations(
        self,
        *,
        folder: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> Tuple[List[Dict[str, Any]], int]:
        clauses = ["case_number = ?", "thread_key IS NOT NULL", "thread_key != ''"]
        params: List[Any] = [self.case_number]
        if folder and folder.lower() not in {"all", "conversations", "search results"}:
            clauses.append("folder = ?")
            params.append(folder)
        where = " AND ".join(clauses)
        conn = self._connect()
        try:
            total = conn.execute(
                f"SELECT COUNT(DISTINCT thread_key) FROM messages WHERE {where}",
                params,
            ).fetchone()[0]
            rows = conn.execute(
                f"""
                SELECT thread_key,
                       MAX(subject) AS subject,
                       MAX(sender) AS sender,
                       MAX(date_utc) AS date_utc,
                       COUNT(*) AS message_count,
                       MAX(has_attachments) AS has_attachments,
                       SUM(CASE WHEN read_flag = 0 THEN 1 ELSE 0 END) AS unread_count
                FROM messages
                WHERE {where}
                GROUP BY thread_key
                ORDER BY date_utc DESC
                LIMIT ? OFFSET ?
                """,
                params + [limit, offset],
            ).fetchall()
            return [dict(row) for row in rows], int(total)
        finally:
            conn.close()

    def get_thread_messages(self, thread_key: str) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT message_id, folder, subject, sender, recipients_to, date_utc,
                       has_attachments, size_bytes, read_flag, thread_key, body_plain, body_html
                FROM messages
                WHERE case_number = ? AND thread_key = ?
                ORDER BY date_utc ASC, message_id ASC
                """,
                (self.case_number, thread_key),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def get_message(self, message_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM messages WHERE message_id = ?", (message_id,)).fetchone()
            if row is None:
                return None
            payload = dict(row)
            attachments = conn.execute(
                "SELECT * FROM mail_attachments WHERE message_id = ? ORDER BY filename",
                (message_id,),
            ).fetchall()
            payload["attachments"] = [dict(item) for item in attachments]
            return payload
        finally:
            conn.close()
