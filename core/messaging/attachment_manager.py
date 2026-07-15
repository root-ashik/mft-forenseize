"""Links parsed message attachments to evidence rows and persists attachment metadata.

Parsers describe attachments with optional ``evidence_id``, ``hash``, and
``source_path`` hints; this manager resolves those against already-acquired
evidence (via :class:`~database.repositories.evidence_repository.EvidenceRepository`)
when possible, then writes the generic ``attachments`` row. It never reads
application databases -- only the evidence table and the attachment fields
the parser already extracted.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from core.messaging.models import Attachment
from database.repositories.attachment_repository import AttachmentRepository
from database.repositories.evidence_repository import EvidenceRepository


class AttachmentManager:
    """Create and link ``attachments`` rows for one message."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.attachment_repository = AttachmentRepository(db_path)
        self.evidence_repository = EvidenceRepository(db_path)

    def resolve_evidence_id(
        self,
        attachment: Attachment,
        case_number: str,
        device_uid: str,
    ) -> Optional[int]:
        """Best-effort lookup of an already-registered evidence row for this attachment."""
        if attachment.evidence_id is not None:
            return attachment.evidence_id
        if attachment.hash:
            rows = self.evidence_repository.filter(
                case_number=case_number,
                device_uid=device_uid,
                hash_query=attachment.hash,
                limit=1,
            )
            if rows:
                return rows[0]["id"]
        if attachment.source_path:
            row = self.evidence_repository.find_by_case_and_path(case_number, device_uid, attachment.source_path)
            if row:
                return row["id"]
        if attachment.filename:
            rows = self.evidence_repository.filter(
                case_number=case_number,
                device_uid=device_uid,
                query=Path(attachment.filename).name,
                limit=5,
            )
            for row in rows:
                filename = (row.get("filename") or "").lower()
                path_text = (row.get("path") or row.get("destination_path") or "").lower()
                target = attachment.filename.lower()
                if filename == target or target in path_text:
                    return row["id"]
        return None

    def store_attachments(
        self,
        message_id: int,
        attachments: List[Attachment],
        case_number: str,
        device_uid: str,
    ) -> List[Dict[str, Any]]:
        """Persist every attachment for ``message_id`` and return the stored rows."""
        stored: List[Dict[str, Any]] = []
        for attachment in attachments:
            evidence_id = self.resolve_evidence_id(attachment, case_number, device_uid)
            if evidence_id is not None:
                attachment.evidence_id = evidence_id
                evidence_row = self.evidence_repository.find_by_id(evidence_id)
                if evidence_row:
                    attachment.filename = attachment.filename or evidence_row.get("filename")
                    attachment.mime_type = attachment.mime_type or evidence_row.get("mime_type")
                    attachment.size = attachment.size if attachment.size is not None else evidence_row.get("size")
                    attachment.hash = attachment.hash or evidence_row.get("sha256")

            fields = attachment.to_fields(message_id=message_id)
            stored.append(self.attachment_repository.insert(fields))
        return stored

    def primary_attachment_id(self, stored_attachments: List[Dict[str, Any]]) -> Optional[int]:
        """Return the first attachment ID for linking on the parent ``messages`` row."""
        if not stored_attachments:
            return None
        return stored_attachments[0].get("attachment_id")
