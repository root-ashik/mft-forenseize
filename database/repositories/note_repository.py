"""Repository for investigator notes attached to evidence items.

Modeled as a separate one-to-many ``evidence_notes`` table (rather than a
single overwritable text column on ``evidence``) so multiple, individually
timestamped and attributable notes can be kept per evidence item -- the
more forensically correct shape for an audit trail.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from database.mft_database import MFTDatabase, get_db


class NoteRepository:
    """CRUD for the ``evidence_notes`` table."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self):
        return self.db._connect()

    def add_note(self, evidence_id: int, note_text: str, author: Optional[str] = None) -> Dict[str, Any]:
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn = self._connect()
        try:
            cursor = conn.execute(
                "INSERT INTO evidence_notes (evidence_id, note_text, author, created_at) VALUES (?, ?, ?, ?)",
                (evidence_id, note_text, author, created_at),
            )
            conn.commit()
            note_id = cursor.lastrowid
        finally:
            conn.close()
        return self.find_by_id(note_id)

    def find_by_id(self, note_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM evidence_notes WHERE note_id = ?", (note_id,)).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def list_notes(self, evidence_id: int) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM evidence_notes WHERE evidence_id = ? ORDER BY created_at ASC",
                (evidence_id,),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def delete_note(self, note_id: int) -> None:
        conn = self._connect()
        try:
            conn.execute("DELETE FROM evidence_notes WHERE note_id = ?", (note_id,))
            conn.commit()
        finally:
            conn.close()
