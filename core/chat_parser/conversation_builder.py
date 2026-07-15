"""Assemble ParsedMessagingData from WhatsApp acquired artifacts."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

from core.chat_parser.attachment_builder import AttachmentBuilder
from core.chat_parser.call_builder import CallBuilder
from core.chat_parser.evidence_mapper import EvidenceMapper
from core.chat_parser.group_builder import GroupBuilder
from core.chat_parser.message_builder import MessageBuilder
from core.chat_parser.models import RecoveryArtifact, RecoveryContext, RecoveryMessage
from core.chat_parser.participant_builder import ParticipantBuilder
from core.chat_parser.reply_builder import ReplyBuilder
from core.chat_parser.status_builder import StatusBuilder
from core.chat_parser.timeline_mapper import TimelineMapper
from core.messaging.models import Conversation, Message, Participant
from core.messaging.parser_base import ParsedConversation, ParsedMessagingData, ParsedTimelineEvent
from core.messaging.parsers.whatsapp_db_reader import (
    WhatsAppDatabaseReader,
    is_encrypted_whatsapp_db,
    normalize_timestamp,
    validate_whatsapp_database,
)


EXPORT_LINE = re.compile(
    r"^\[(?P<date>\d{1,2}/\d{1,2}/\d{2,4}),?\s*(?P<time>\d{1,2}:\d{2}(?::\d{2})?(?:\s*[APMapm]{2})?)\]\s*(?P<body>.+)$"
)
EXPORT_LINE_ALT = re.compile(
    r"^(?P<date>\d{1,2}/\d{1,2}/\d{4}),\s*(?P<time>\d{1,2}:\d{2}(?::\d{2})?)\s*-\s*(?P<sender>[^:]+):\s*(?P<body>.+)$"
)


class WhatsAppConversationBuilder:
    """Build framework-native parsed data from acquired artifacts."""

    def __init__(self, context: RecoveryContext, evidence_index: List[dict]) -> None:
        self.context = context
        self.evidence_root = Path(context.evidence_root)
        self.device_root = Path(context.device_root or Path(context.evidence_root).parent)
        self.evidence_mapper = EvidenceMapper(evidence_index, self.device_root)
        self.attachment_builder = AttachmentBuilder(self.evidence_mapper, self.evidence_root)
        self.message_builder = MessageBuilder(self.attachment_builder, ReplyBuilder())
        self.participant_builder = ParticipantBuilder()
        self.group_builder = GroupBuilder()
        self.call_builder = CallBuilder()
        self.status_builder = StatusBuilder()
        self.timeline_mapper = TimelineMapper()

    def from_sqlite_artifact(self, artifact: RecoveryArtifact) -> ParsedMessagingData:
        parsed = ParsedMessagingData()
        db_path = Path(artifact.path)
        if is_encrypted_whatsapp_db(db_path):
            from core.messaging.whatsapp_backup_decrypt import decrypt_whatsapp_backup, decrypted_output_path
            from core.messaging.whatsapp_key_resolver import resolve_backup_key

            key = resolve_backup_key(self.evidence_root)
            if key is None:
                parsed.warnings.append("Encrypted database skipped — backup key required")
                return parsed
            output = decrypted_output_path(db_path, self.evidence_root)
            decrypt_result = decrypt_whatsapp_backup(db_path, key, output)
            if not decrypt_result.success:
                parsed.warnings.append(decrypt_result.error or "Encrypted database decryption failed")
                return parsed
            db_path = output

        validation = validate_whatsapp_database(db_path)
        if not validation.is_valid:
            parsed.warnings.extend(validation.errors)
            return parsed
        parsed.warnings.extend(validation.warnings)

        with WhatsAppDatabaseReader(str(db_path)) as reader:
            parsed.warnings.extend(reader.warnings)
            for chat in reader.iter_chats():
                try:
                    pc, events = self._parse_chat(reader, chat, artifact)
                    parsed.conversations.append(pc)
                    parsed.timeline_events.extend(events)
                except Exception as exc:
                    parsed.warnings.append(f"Failed chat {chat.jid}: {exc}")

            for call in reader.iter_call_log():
                try:
                    parsed.timeline_events.extend(self.call_builder.build_timeline_events(call))
                except Exception as exc:
                    parsed.warnings.append(f"Failed call {call.call_id}: {exc}")

        status_msgs, status_events = self.status_builder.catalog_status_files(
            self.evidence_root, self.attachment_builder
        )
        if status_events:
            parsed.timeline_events.extend(status_events)
            parsed.warnings.append(
                f"Cataloged {len(status_msgs)} status media items (metadata only — no fabricated chats)"
            )
        return parsed

    def _parse_chat(
        self,
        reader: WhatsAppDatabaseReader,
        chat,
        artifact: RecoveryArtifact,
    ) -> Tuple[ParsedConversation, List[ParsedTimelineEvent]]:
        conversation = self.group_builder.build_framework_conversation(
            self.context.case_number,
            self.context.device_uid,
            chat,
            reader,
            evidence_id=artifact.evidence_id,
        )
        participants: List[Participant] = []
        members = self.group_builder.build_members(reader, chat.jid) if chat.is_group else []
        timeline_events: List[ParsedTimelineEvent] = list(self.timeline_mapper.events_for_group(chat))

        if chat.is_group:
            _, framework_participants = self.participant_builder.build_group_participants(reader, chat.jid)
            participants.extend(framework_participants)
            for row in reader.iter_group_participants(chat.jid):
                if row.join_time:
                    timeline_events.append(
                        self.timeline_mapper.events_for_participant(
                            chat.jid,
                            row.participant_jid,
                            joined=True,
                            timestamp=normalize_timestamp(row.join_time),
                        )
                    )

        messages: List[Message] = []
        seen_profiles: set[str] = set()
        skipped: List[str] = []
        for row in reader.iter_messages_for_chat(chat):
            try:
                _recovery, framework, participants = self.message_builder.build_pair(
                    reader,
                    row,
                    chat,
                    source_file=artifact.path,
                    evidence_id=artifact.evidence_id,
                    acquisition_method=artifact.acquisition_method,
                    seen_profiles=seen_profiles,
                    participants=participants,
                )
                messages.append(framework)
                timeline_events.extend(self.timeline_mapper.events_for_message(row, framework))
            except Exception as exc:
                skipped.append(f"Skipped message {row.message_id}: {exc}")

        if skipped:
            reader.warnings.extend(skipped)

        return ParsedConversation(
            conversation=conversation,
            participants=participants,
            members=members,
            messages=messages,
        ), timeline_events

    def from_export_artifact(self, artifact: RecoveryArtifact) -> ParsedMessagingData:
        parsed = ParsedMessagingData()
        path = Path(artifact.path)
        if not path.exists():
            parsed.warnings.append(f"Export file missing: {path}")
            return parsed

        conversation = Conversation(
            case_number=self.context.case_number,
            device_uid=self.context.device_uid,
            app_key="whatsapp",
            external_conversation_id="export:whatsapp",
            conversation_name="Exported Chat",
            conversation_type="private",
            evidence_id=artifact.evidence_id,
            metadata={"source": "exported_chat", "path": str(path)},
        )
        messages: List[Message] = []
        participants: List[Participant] = []
        seen_senders: set[str] = set()

        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or "end-to-end encrypted" in line.lower():
                continue
            match = EXPORT_LINE_ALT.match(line) or EXPORT_LINE.match(line)
            if not match:
                continue
            groups = match.groupdict()
            sender = groups.get("sender") or "Unknown"
            body = groups.get("body") or ""
            if ": " in body and not groups.get("sender"):
                sender, _, body = body.partition(": ")
            ts = self._parse_export_timestamp(groups.get("date", ""), groups.get("time", ""))
            if sender not in seen_senders:
                seen_senders.add(sender)
                participants.append(
                    Participant(display_name=sender, profile_identifier=sender, metadata={"from_export": True})
                )
            external_id = f"export-{len(messages)+1}"
            eid, sha, source, method = self.evidence_mapper.link_fields(filename=path.name)
            messages.append(
                Message(
                    external_message_id=external_id,
                    timestamp_utc=ts,
                    message_type="text",
                    sender_external_id=sender,
                    body=body,
                    evidence_id=artifact.evidence_id or eid,
                    metadata={
                        "from_export": True,
                        "source_file": str(path),
                        "sha256": artifact.sha256 or sha,
                        "acquisition_method": artifact.acquisition_method or method,
                    },
                )
            )
            parsed.timeline_events.append(
                ParsedTimelineEvent(
                    event_type="message_received",
                    title="Exported message",
                    description=body[:120],
                    event_timestamp_utc=ts,
                    dedup_key=f"chat_parser:whatsapp:export:{external_id}",
                    evidence_id=artifact.evidence_id,
                    metadata={"app_key": "whatsapp", "export": True},
                )
            )

        if not messages:
            parsed.warnings.append("No messages parsed from export file")
            return parsed

        parsed.conversations.append(
            ParsedConversation(conversation=conversation, participants=participants, messages=messages)
        )
        return parsed

    @staticmethod
    def _parse_export_timestamp(date_part: str, time_part: str) -> str:
        for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M"):
            try:
                return datetime.strptime(f"{date_part} {time_part}", fmt).isoformat()
            except ValueError:
                continue
        return datetime.now().isoformat()
