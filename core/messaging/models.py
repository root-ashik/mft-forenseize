"""Data models shared by every messaging-application parser.

These dataclasses are the common currency between a
:class:`~core.messaging.parser_base.MessagingParser` implementation (which
only knows how to read one app's on-device data) and
:class:`~core.messaging.engine.MessagingEngine` (which stores that data
into the generic ``conversations``/``participants``/``messages``/...
tables). A parser never sees SQL or repository objects; it only builds
these plain objects and hands them back via
:class:`~core.messaging.parser_base.ParsedMessagingData`.

Every model mirrors one table from ``FORENSIC_ARCHITECTURE.md`` §4.3
(Phase 5.1). Natural/external keys (``external_conversation_id``,
``external_message_id``, ``profile_identifier``) are how
:class:`~core.messaging.conversation_builder.ConversationBuilder` finds
or creates rows without ever inserting duplicates when a parser is
re-run.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

#: Conversation types (kept small and fixed, mirroring the spec's
#: Private/Group/Channel list).
CONVERSATION_PRIVATE = "private"
CONVERSATION_GROUP = "group"
CONVERSATION_CHANNEL = "channel"
VALID_CONVERSATION_TYPES = (CONVERSATION_PRIVATE, CONVERSATION_GROUP, CONVERSATION_CHANNEL)

#: Generic message types a parser may report; ``metadata`` carries any
#: app-specific nuance beyond this fixed set.
MESSAGE_TYPE_TEXT = "text"
MESSAGE_TYPE_IMAGE = "image"
MESSAGE_TYPE_VIDEO = "video"
MESSAGE_TYPE_AUDIO = "audio"
MESSAGE_TYPE_DOCUMENT = "document"
MESSAGE_TYPE_LOCATION = "location"
MESSAGE_TYPE_CALL = "call"
MESSAGE_TYPE_SYSTEM = "system"
MESSAGE_TYPE_UNKNOWN = "unknown"


def _dump_metadata(metadata: Optional[Dict[str, Any]]) -> Optional[str]:
    return json.dumps(metadata) if metadata is not None else None


@dataclass
class Conversation:
    """One conversation/thread/group/channel, scoped to one case/device/app."""

    case_number: str
    device_uid: str
    app_key: str
    external_conversation_id: Optional[str] = None
    conversation_name: Optional[str] = None
    conversation_type: str = CONVERSATION_PRIVATE
    created_time: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Optional[Dict[str, Any]] = field(default=None)

    def __post_init__(self) -> None:
        if self.conversation_type not in VALID_CONVERSATION_TYPES:
            self.conversation_type = CONVERSATION_PRIVATE

    def to_fields(self) -> Dict[str, Any]:
        return {
            "case_number": self.case_number,
            "device_uid": self.device_uid,
            "app_key": self.app_key,
            "external_conversation_id": self.external_conversation_id,
            "conversation_name": self.conversation_name,
            "conversation_type": self.conversation_type,
            "created_time": self.created_time,
            "evidence_id": self.evidence_id,
            "metadata_json": _dump_metadata(self.metadata),
        }


@dataclass
class Participant:
    """One participant within a single conversation (see module docstring for scoping rationale)."""

    display_name: Optional[str] = None
    phone: Optional[str] = None
    username: Optional[str] = None
    profile_identifier: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = field(default=None)

    def to_fields(self, conversation_id: int) -> Dict[str, Any]:
        return {
            "conversation_id": conversation_id,
            "display_name": self.display_name,
            "phone": self.phone,
            "username": self.username,
            "profile_identifier": self.profile_identifier,
            "metadata_json": _dump_metadata(self.metadata),
        }


@dataclass
class ConversationMember:
    """One membership period of a participant in a group/channel conversation."""

    role: Optional[str] = None
    joined_time: Optional[str] = None
    left_time: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = field(default=None)

    def to_fields(self, conversation_id: int, participant_id: int) -> Dict[str, Any]:
        return {
            "conversation_id": conversation_id,
            "participant_id": participant_id,
            "role": self.role,
            "joined_time": self.joined_time,
            "left_time": self.left_time,
            "metadata_json": _dump_metadata(self.metadata),
        }


@dataclass
class Attachment:
    """One file attached to a message, linked to its already-acquired evidence row when known."""

    filename: Optional[str] = None
    mime_type: Optional[str] = None
    size: Optional[int] = None
    hash: Optional[str] = None
    thumbnail: Optional[str] = None
    evidence_id: Optional[int] = None
    source_path: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = field(default=None)

    def to_fields(self, message_id: Optional[int] = None) -> Dict[str, Any]:
        return {
            "message_id": message_id,
            "evidence_id": self.evidence_id,
            "filename": self.filename,
            "mime_type": self.mime_type,
            "size": self.size,
            "hash": self.hash,
            "thumbnail": self.thumbnail,
            "metadata_json": _dump_metadata(self.metadata),
        }


@dataclass
class MessageReaction:
    """One reaction (emoji/text) to a message, optionally attributed to a participant."""

    reaction: str
    participant_external_id: Optional[str] = None
    reacted_time: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = field(default=None)

    def to_fields(self, message_id: int, participant_id: Optional[int]) -> Dict[str, Any]:
        return {
            "message_id": message_id,
            "participant_id": participant_id,
            "reaction": self.reaction,
            "reacted_time": self.reacted_time,
            "metadata_json": _dump_metadata(self.metadata),
        }


@dataclass
class MessageCall:
    """One voice/video call log entry within a conversation."""

    call_type: Optional[str] = None
    call_direction: Optional[str] = None
    duration_seconds: Optional[int] = None
    started_time: Optional[str] = None
    ended_time: Optional[str] = None
    participant_external_id: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = field(default=None)

    def to_fields(self, conversation_id: int, message_id: Optional[int], participant_id: Optional[int]) -> Dict[str, Any]:
        return {
            "message_id": message_id,
            "conversation_id": conversation_id,
            "call_type": self.call_type,
            "call_direction": self.call_direction,
            "duration_seconds": self.duration_seconds,
            "started_time": self.started_time,
            "ended_time": self.ended_time,
            "participant_id": participant_id,
            "metadata_json": _dump_metadata(self.metadata),
        }


@dataclass
class MessageLocation:
    """One shared-location payload attached to a message."""

    latitude: Optional[float] = None
    longitude: Optional[float] = None
    address: Optional[str] = None
    accuracy: Optional[float] = None
    metadata: Optional[Dict[str, Any]] = field(default=None)

    def to_fields(self, message_id: int) -> Dict[str, Any]:
        return {
            "message_id": message_id,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "address": self.address,
            "accuracy": self.accuracy,
            "metadata_json": _dump_metadata(self.metadata),
        }


@dataclass
class Message:
    """One message. ``sender``/``receiver`` reference participants by their *external* (app-native) ID.

    ``conversation_builder`` resolves ``sender_external_id``/
    ``receiver_external_id`` to real ``participant_id`` values at
    persistence time -- a parser never needs to know a participant's
    database-assigned ID, only the identifier already visible in the
    app's own data.
    """

    timestamp_utc: str
    message_type: str = MESSAGE_TYPE_TEXT
    external_message_id: Optional[str] = None
    sender_external_id: Optional[str] = None
    receiver_external_id: Optional[str] = None
    body: Optional[str] = None
    reply_to_external_id: Optional[str] = None
    forwarded: bool = False
    edited: bool = False
    deleted: bool = False
    recovered: bool = False
    evidence_id: Optional[int] = None
    metadata: Optional[Dict[str, Any]] = field(default=None)
    attachments: List[Attachment] = field(default_factory=list)
    reactions: List[MessageReaction] = field(default_factory=list)
    call: Optional[MessageCall] = None
    location: Optional[MessageLocation] = None

    def to_fields(
        self,
        case_number: str,
        device_uid: str,
        conversation_id: int,
        app_key: str,
        sender_participant_id: Optional[int] = None,
        receiver_participant_id: Optional[int] = None,
        reply_to_message_id: Optional[int] = None,
        attachment_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "conversation_id": conversation_id,
            "app_key": app_key,
            "external_message_id": self.external_message_id,
            "sender_participant_id": sender_participant_id,
            "receiver_participant_id": receiver_participant_id,
            "timestamp_utc": self.timestamp_utc,
            "message_type": self.message_type,
            "body": self.body,
            "reply_to_message_id": reply_to_message_id,
            "forwarded_flag": self.forwarded,
            "edited_flag": self.edited,
            "deleted_flag": self.deleted,
            "recovered_flag": self.recovered,
            "attachment_id": attachment_id,
            "evidence_id": self.evidence_id,
            "metadata_json": _dump_metadata(self.metadata),
        }
