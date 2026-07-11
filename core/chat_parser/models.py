"""Normalized recovery models for Phase 8.2 WhatsApp Conversation Recovery."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

# Deletion / presence indicators — never fabricate content.
DELETION_RECOVERED = "Recovered"
DELETION_PRESENT = "Present"
DELETION_MISSING = "Missing"
DELETION_GAP = "Gap"
DELETION_BACKUP_ONLY = "Backup Only"
DELETION_WAL_CANDIDATE = "WAL Candidate"
DELETION_UNKNOWN = "Unknown"

# Message types (Phase 8.2)
MSG_TEXT = "text"
MSG_IMAGE = "image"
MSG_VIDEO = "video"
MSG_VOICE = "voice_note"
MSG_AUDIO = "audio"
MSG_DOCUMENT = "document"
MSG_GIF = "gif"
MSG_STICKER = "sticker"
MSG_CONTACT = "contact"
MSG_LOCATION = "location"
MSG_LIVE_LOCATION = "live_location"
MSG_SYSTEM = "system"
MSG_CALL = "call"
MSG_UNKNOWN = "unknown"


@dataclass
class RecoveryParticipant:
    jid: str
    display_name: Optional[str] = None
    phone: Optional[str] = None
    role: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class RecoveryAttachment:
    message_id: Optional[str] = None
    evidence_id: Optional[int] = None
    sha256: Optional[str] = None
    mime: Optional[str] = None
    filename: Optional[str] = None
    size: Optional[int] = None
    source_file: Optional[str] = None
    acquisition_method: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class RecoveryMessage:
    id: str
    conversation: str
    sender: Optional[str] = None
    receiver: Optional[str] = None
    timestamp: str = ""
    body: Optional[str] = None
    status: str = DELETION_PRESENT
    message_type: str = MSG_TEXT
    reply_to_id: Optional[str] = None
    forwarded: bool = False
    evidence_id: Optional[int] = None
    source_file: Optional[str] = None
    sha256: Optional[str] = None
    acquisition_method: Optional[str] = None
    original_artifact: Optional[str] = None
    attachments: List[RecoveryAttachment] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class RecoveryConversation:
    id: str
    title: Optional[str] = None
    conversation_type: str = "private"
    created: Optional[str] = None
    updated: Optional[str] = None
    participants: List[RecoveryParticipant] = field(default_factory=list)
    messages: List[RecoveryMessage] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class RecoveryArtifact:
    """Source-agnostic acquired artifact consumed by the conversation engine."""

    path: str
    evidence_id: Optional[int] = None
    sha256: Optional[str] = None
    acquisition_method: str = "adb_acquisition"
    original_artifact: Optional[str] = None
    parser_ready: bool = False
    block_reason: Optional[str] = None
    capability: str = "unknown"
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class RecoveryContext:
    case_number: str
    device_uid: str
    evidence_root: str
    device_root: str = ""
    db_path: Optional[str] = None
    case_id: Optional[int] = None
    device_id: Optional[int] = None


@dataclass
class RecoveryResult:
    status: str
    conversations: int = 0
    messages: int = 0
    timeline_events: int = 0
    attachments_linked: int = 0
    warnings: List[str] = field(default_factory=list)
    analytics: Dict[str, Any] = field(default_factory=dict)
