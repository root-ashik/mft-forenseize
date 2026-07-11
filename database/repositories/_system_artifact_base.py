"""Shared upsert/query plumbing for the per-artifact system repositories.

Not part of the public repository API (leading underscore): each concrete
repository (``InstalledApplicationRepository``, ``WifiRepository``, ...)
subclasses this so the ``UNIQUE (case_number, device_uid, source_key,
source_id, external_*_id)`` dedup pattern used across every
``system_*`` artifact table (see ``MFTDatabase._create_system_schema``)
is implemented exactly once, matching
:class:`~database.repositories.browser_artifact_repository.BrowserArtifactRepository`.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from database.mft_database import MFTDatabase, get_db


class BaseSystemArtifactRepository:
    #: Must be overridden by subclasses.
    table: str = ""
    pk_column: str = ""
    external_column: str = ""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self):
        return self.db._connect()

    def find_existing(self, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                f"""
                SELECT * FROM {self.table}
                WHERE case_number = ? AND device_uid = ? AND source_key = ? AND source_id = ? AND {self.external_column} = ?
                """,
                (
                    fields["case_number"],
                    fields["device_uid"],
                    fields["source_key"],
                    fields["source_id"],
                    fields[self.external_column],
                ),
            ).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    #: Kept as a private alias -- some earlier call sites (and the
    #: docstring above) referred to this as ``_find_existing``.
    _find_existing = find_existing

    def upsert(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        """Insert-or-update by the ``UNIQUE`` external-id key.

        Unlike a pure "insert if missing" dedup, an existing row's mutable
        content columns (everything except the identity/key columns) are
        refreshed on every re-run -- a re-acquired Wi-Fi network's
        ``last_connected``, a SIM's ``sim_state``, or a re-scanned
        download's ``modified_time`` must reflect the latest parse, not
        whatever was true the first time this artifact was ever seen.
        """
        existing = self.find_existing(fields)
        if existing is None:
            conn = self._connect()
            try:
                columns = ", ".join(fields.keys())
                placeholders = ", ".join("?" for _ in fields)
                cursor = conn.execute(
                    f"INSERT INTO {self.table} ({columns}) VALUES ({placeholders})",
                    tuple(fields.values()),
                )
                conn.commit()
                row = conn.execute(f"SELECT * FROM {self.table} WHERE {self.pk_column} = ?", (cursor.lastrowid,)).fetchone()
                return dict(row), True
            finally:
                conn.close()

        identity_columns = {"case_number", "device_uid", "source_key", "source_id", self.external_column, "created_at"}
        updatable = {key: value for key, value in fields.items() if key not in identity_columns}
        if updatable:
            conn = self._connect()
            try:
                assignments = ", ".join(f"{column} = ?" for column in updatable)
                conn.execute(
                    f"UPDATE {self.table} SET {assignments} WHERE {self.pk_column} = ?",
                    (*updatable.values(), existing[self.pk_column]),
                )
                conn.commit()
                row = conn.execute(f"SELECT * FROM {self.table} WHERE {self.pk_column} = ?", (existing[self.pk_column],)).fetchone()
                return dict(row), False
            finally:
                conn.close()
        return existing, False

    def upsert_with_diff(self, fields: Dict[str, Any], watch_fields: Tuple[str, ...] = ()) -> Tuple[Dict[str, Any], bool, bool]:
        """Like :meth:`upsert`, but also reports whether any ``watch_fields`` changed.

        Used by :class:`~core.system.artifact_builder.SystemArtifactBuilder`
        to decide which timeline event (``*_detected``/``*_added`` on first
        sight vs. ``*_changed``/``*_modified``/``*_connected`` on a
        meaningful content change) a re-parsed artifact should produce,
        without the parser itself ever touching the database.
        """
        existing = self.find_existing(fields)
        row, created = self.upsert(fields)
        changed = False
        if existing is not None and not created and watch_fields:
            changed = any(existing.get(field) != fields.get(field) for field in watch_fields)
        return row, created, changed

    def filter(
        self,
        *,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        source_key: Optional[str] = None,
        source_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if case_number:
            clauses.append("case_number = ?")
            params.append(case_number)
        if device_uid:
            clauses.append("device_uid = ?")
            params.append(device_uid)
        if source_key:
            clauses.append("source_key = ?")
            params.append(source_key)
        if source_id is not None:
            clauses.append("source_id = ?")
            params.append(source_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = self._connect()
        try:
            rows = conn.execute(f"SELECT * FROM {self.table} {where}", params).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def count(self, case_number: str, device_uid: Optional[str] = None, source_key: Optional[str] = None) -> int:
        clauses = ["case_number = ?"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append("device_uid = ?")
            params.append(device_uid)
        if source_key:
            clauses.append("source_key = ?")
            params.append(source_key)
        where = " AND ".join(clauses)
        conn = self._connect()
        try:
            row = conn.execute(f"SELECT COUNT(*) FROM {self.table} WHERE {where}", params).fetchone()
            return int(row[0])
        finally:
            conn.close()
