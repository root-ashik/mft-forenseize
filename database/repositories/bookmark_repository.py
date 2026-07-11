"""Repository for evidence bookmarking (``evidence.bookmark_flag``)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from database.mft_database import MFTDatabase, get_db
from database.repositories.evidence_repository import EvidenceRepository


class BookmarkRepository:
    """Marks evidence rows of interest so an examiner can filter down to them later."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()
        self.evidence_repository = EvidenceRepository(db_path)

    def _connect(self):
        return self.db._connect()

    def bookmark(self, evidence_id: int, flag: bool = True) -> Optional[Dict[str, Any]]:
        """Set (or clear, with ``flag=False``) the bookmark on an evidence row."""
        conn = self._connect()
        try:
            conn.execute(
                "UPDATE evidence SET bookmark_flag = ? WHERE id = ?",
                (1 if flag else 0, evidence_id),
            )
            conn.commit()
        finally:
            conn.close()
        return self.evidence_repository.find_by_id(evidence_id)

    def is_bookmarked(self, evidence_id: int) -> bool:
        record = self.evidence_repository.find_by_id(evidence_id)
        return bool(record and record.get("bookmark_flag"))

    def list_bookmarked(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        return self.evidence_repository.filter(case_number=case_number, device_uid=device_uid, bookmark_flag=True)
