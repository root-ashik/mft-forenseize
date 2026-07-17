"""Repository for one-time legacy evidence-index migration bookkeeping.

Cases acquired before Phase 3.2 never wrote per-file ``evidence`` rows --
their only metadata record is ``evidence_index.json`` on disk. Phase 3.3's
Evidence Viewer reads exclusively from SQLite, so
:func:`core.evidence.legacy_migration.migrate_legacy_evidence_index` uses
this repository to guarantee that backfill import runs **at most once**
per (case, device): once a row exists here, the importer -- and therefore
any filesystem access for metadata -- never runs again for that pair.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any, Dict, Optional

from database.mft_database import MFTDatabase, get_db


class EvidenceMigrationRepository:
    """Tracks which (case_number, device_uid) pairs have completed the legacy import."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self):
        return self.db._connect()

    def is_migrated(self, case_number: str, device_uid: str) -> bool:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT 1 FROM evidence_migrations WHERE case_number = ? AND device_uid = ?",
                (case_number, device_uid),
            ).fetchone()
            return row is not None
        finally:
            conn.close()

    def get_status(self, case_number: str, device_uid: str) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM evidence_migrations WHERE case_number = ? AND device_uid = ?",
                (case_number, device_uid),
            ).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def mark_migrated(
        self,
        case_number: str,
        device_uid: str,
        source_path: Optional[str] = None,
        records_imported: int = 0,
    ) -> Dict[str, Any]:
        """Record that (case_number, device_uid) has been considered for migration.

        Idempotent (``ON CONFLICT ... DO UPDATE``): calling this more than
        once for the same pair updates the bookkeeping row instead of
        raising or creating a duplicate, but the importer itself always
        checks :meth:`is_migrated` first so it never re-imports.
        """
        migrated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO evidence_migrations (case_number, device_uid, migrated_at, source_path, records_imported)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(case_number, device_uid) DO UPDATE SET
                    migrated_at = excluded.migrated_at,
                    source_path = excluded.source_path,
                    records_imported = excluded.records_imported
                """,
                (case_number, device_uid, migrated_at, source_path, records_imported),
            )
            conn.commit()
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower():
                raise
            conn.rollback()
            return self.get_status(case_number, device_uid) or {
                "case_number": case_number,
                "device_uid": device_uid,
                "migrated_at": migrated_at,
                "source_path": source_path,
                "records_imported": records_imported,
            }
        finally:
            conn.close()
        return self.get_status(case_number, device_uid)
