"""Publish imported mail into the main ONE4ALL timeline."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Iterable, List, Optional

from core.mail.models import MailMessageRecord
from core.timeline.models import TimelineEvent
from database.repositories.timeline_repository import TimelineRepository


def _normalize_timestamp(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
    return text.replace("T", " ")[:19]


def build_mail_timeline_events(
    records: Iterable[MailMessageRecord],
    *,
    case_number: str,
    device_uid: str,
    include_attachments: bool = True,
) -> List[TimelineEvent]:
    events: List[TimelineEvent] = []
    for record in records:
        folder = (record.folder or "Inbox").lower()
        if folder == "sent":
            event_type = "message_sent"
            title = f"Mail sent: {record.subject or '(No Subject)'}"
        elif folder in {"trash", "deleted"}:
            event_type = "message_deleted"
            title = f"Mail deleted: {record.subject or '(No Subject)'}"
        else:
            event_type = "message_received"
            title = f"Mail received: {record.subject or '(No Subject)'}"
        dedup_key = f"mail:{record.sha256}:{event_type}"
        events.append(
            TimelineEvent(
                case_number=case_number,
                device_uid=device_uid,
                event_timestamp_utc=_normalize_timestamp(record.date_utc),
                event_type=event_type,
                title=title,
                source="mail",
                dedup_key=dedup_key,
                evidence_id=record.evidence_id,
                collector_name="mail_import",
                artifact_type="email_message",
                category="mail",
                description=record.sender or "",
                source_file=record.source_path,
                metadata={
                    "subject": record.subject,
                    "folder": record.folder,
                    "message_id": record.message_id,
                    "thread_key": record.thread_key,
                    "has_attachments": record.has_attachments,
                },
            )
        )
        if include_attachments:
            for attachment in record.attachments:
                events.append(
                    TimelineEvent(
                        case_number=case_number,
                        device_uid=device_uid,
                        event_timestamp_utc=_normalize_timestamp(record.date_utc),
                        event_type="attachment_sent" if folder == "sent" else "attachment_received",
                        title=f"Mail attachment: {attachment.filename}",
                        source="mail",
                        dedup_key=f"mail:attachment:{attachment.sha256}",
                        evidence_id=attachment.evidence_id,
                        collector_name="mail_import",
                        artifact_type="email_attachment",
                        category="mail",
                        description=attachment.mime_type,
                        source_file=attachment.local_path,
                        metadata={"parent_message_sha256": record.sha256, "filename": attachment.filename},
                    )
                )
    return events


def publish_mail_timeline(
    records: Iterable[MailMessageRecord],
    *,
    case_number: str,
    device_uid: str,
    db_path: Optional[str] = None,
    include_attachments: bool = True,
) -> int:
    events = build_mail_timeline_events(
        records,
        case_number=case_number,
        device_uid=device_uid,
        include_attachments=include_attachments,
    )
    if not events:
        return 0
    repo = TimelineRepository(db_path)
    return repo.bulk_insert_events([event.to_fields() for event in events])
