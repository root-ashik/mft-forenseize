"""Link WhatsApp media artifacts to messages via evidence index."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from core.chat_parser.evidence_mapper import EvidenceMapper
from core.chat_parser.models import RecoveryAttachment
from core.messaging.models import Attachment
from core.messaging.parsers.whatsapp_db_reader import WhatsAppMessageRow


class AttachmentBuilder:
    """Associate images, video, voice notes, documents, GIFs, stickers with messages."""

    VOICE_TYPE = 2
    GIF_TYPE = 8
    STICKER_TYPE = 13

    def __init__(self, evidence_mapper: EvidenceMapper, evidence_root: Path) -> None:
        self.evidence_mapper = evidence_mapper
        self.evidence_root = Path(evidence_root)

    def build_recovery_attachment(self, row: WhatsAppMessageRow) -> List[RecoveryAttachment]:
        if not row.media_name and not row.thumb_image:
            return []
        filename = Path(row.media_name).name if row.media_name else "attachment.bin"
        eid, sha, source, method = self.evidence_mapper.link_fields(filename=filename)
        mime = row.media_mime_type
        if row.media_wa_type == self.GIF_TYPE:
            mime = mime or "image/gif"
        if row.media_wa_type == self.STICKER_TYPE:
            mime = mime or "image/webp"
        return [
            RecoveryAttachment(
                message_id=f"wa-msg-{row.message_id}",
                evidence_id=eid,
                sha256=sha,
                mime=mime,
                filename=filename,
                size=row.media_size,
                source_file=source,
                acquisition_method=method,
                metadata={"media_wa_type": row.media_wa_type, "linked": eid is not None},
            )
        ]

    def build_framework_attachment(self, row: WhatsAppMessageRow) -> List[Attachment]:
        results: List[Attachment] = []
        for rec in self.build_recovery_attachment(row):
            results.append(
                Attachment(
                    filename=rec.filename,
                    mime_type=rec.mime,
                    size=rec.size,
                    hash=rec.sha256,
                    evidence_id=rec.evidence_id,
                    source_path=rec.source_file,
                    metadata={"linked": rec.evidence_id is not None},
                )
            )
        return results

    def link_profile_photo(self, filename: str) -> Optional[RecoveryAttachment]:
        eid, sha, source, method = self.evidence_mapper.link_fields(filename=filename)
        if not eid:
            return None
        return RecoveryAttachment(
            evidence_id=eid,
            sha256=sha,
            filename=filename,
            source_file=source,
            acquisition_method=method,
            metadata={"artifact": "profile_photo"},
        )

    def link_status_media(self, filename: str) -> Optional[RecoveryAttachment]:
        eid, sha, source, method = self.evidence_mapper.link_fields(filename=filename)
        if not eid:
            return None
        return RecoveryAttachment(
            evidence_id=eid,
            sha256=sha,
            filename=filename,
            source_file=source,
            acquisition_method=method,
            metadata={"artifact": "status_media"},
        )
