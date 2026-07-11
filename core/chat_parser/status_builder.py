"""Catalog WhatsApp Status media — metadata only, no fabricated messages."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from core.chat_parser.attachment_builder import AttachmentBuilder
from core.chat_parser.models import DELETION_PRESENT, RecoveryMessage
from core.messaging.parser_base import ParsedTimelineEvent


class StatusBuilder:
    """Status / Stories artifacts are cataloged; conversations are not invented."""

    def catalog_status_files(
        self,
        evidence_root: Path,
        attachment_builder: AttachmentBuilder,
    ) -> tuple[List[RecoveryMessage], List[ParsedTimelineEvent]]:
        """Return metadata-only placeholders when status media exists on disk."""
        messages: List[RecoveryMessage] = []
        events: List[ParsedTimelineEvent] = []
        status_dirs = (
            evidence_root / "whatsapp_media",
            evidence_root / "whatsapp_images",
        )
        seen: set[str] = set()
        for root in status_dirs:
            if not root.exists():
                continue
            for path in root.rglob("*"):
                if not path.is_file():
                    continue
                lower = str(path).lower()
                if ".statuses" not in lower and "status" not in lower:
                    continue
                if path.name in seen:
                    continue
                seen.add(path.name)
                attachment = attachment_builder.link_status_media(path.name)
                if not attachment:
                    continue
                msg_id = f"status-meta-{path.name}"
                messages.append(
                    RecoveryMessage(
                        id=msg_id,
                        conversation="whatsapp_status",
                        body=f"Status media: {path.name}",
                        status=DELETION_PRESENT,
                        message_type="image",
                        evidence_id=attachment.evidence_id,
                        source_file=attachment.source_file,
                        sha256=attachment.sha256,
                        acquisition_method=attachment.acquisition_method,
                        metadata={"status_catalog": True, "no_conversation_fabricated": True},
                        attachments=[attachment],
                    )
                )
                events.append(
                    ParsedTimelineEvent(
                        event_type="status_updated",
                        title="Status media cataloged",
                        description=path.name,
                        event_timestamp_utc="",
                        dedup_key=f"chat_parser:whatsapp:status:{path.name}",
                        evidence_id=attachment.evidence_id,
                        metadata={"filename": path.name, "app_key": "whatsapp"},
                    )
                )
        return messages, events
