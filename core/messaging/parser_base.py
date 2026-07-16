"""Abstract base every messaging-application parser must implement.

Per Phase 5.1's scope, no concrete parser (WhatsApp/Telegram/Signal/...)
is implemented here -- only the contract future parsers plug into. A
parser implementation should only need to override :meth:`MessagingParser.discover`,
:meth:`MessagingParser.validate`, and :meth:`MessagingParser.parse`;
everything else (finding-or-creating conversations/participants,
resolving attachments to evidence, deduping messages, persisting rows,
publishing timeline events) is handled by
:class:`core.messaging.engine.MessagingEngine`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

ProgressCallback = Callable[[int, str, str], None]

from core.messaging.models import Conversation, ConversationMember, Message, Participant


@dataclass
class ParserContext:
    """Everything a parser needs to locate and interpret one device's acquired evidence.

    ``evidence_root`` is the acquisition's on-disk evidence folder for
    this case/device (e.g. ``cases/<case>/devices/<device>/evidence``);
    parsers read already-acquired files from here, they never talk to
    the device (ADB) directly -- messaging parsing always runs against
    completed acquisitions.
    """

    case_number: str
    device_uid: str
    evidence_root: str
    case_id: Optional[int] = None
    device_id: Optional[int] = None
    progress_callback: Optional[ProgressCallback] = None
    lightweight_storage: bool = False


@dataclass
class ParserSource:
    """One candidate data source discovered by :meth:`MessagingParser.discover` (usually a database file).

    ``evidence_id`` is populated when the source file is already a
    registered evidence row (the common case for anything under
    ``evidence_root``), letting the engine link parsed conversations/
    messages back to their originating artifact without re-hashing it.
    """

    path: str
    description: str = ""
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedConversation:
    """One parsed conversation plus everything discovered inside it."""

    conversation: Conversation
    participants: List[Participant] = field(default_factory=list)
    members: List[ConversationMember] = field(default_factory=list)
    messages: List[Message] = field(default_factory=list)


@dataclass
class ParsedTimelineEvent:
    """One timeline event produced by a parser for :class:`~core.messaging.engine.MessagingEngine` to publish."""

    event_type: str
    title: str
    event_timestamp_utc: str
    dedup_key: str
    description: Optional[str] = None
    evidence_id: Optional[int] = None
    artifact_type: str = "message"
    category: str = "Messaging"
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedMessagingData:
    """The full, framework-native output of one :meth:`MessagingParser.parse` call.

    A parser returns plain :mod:`core.messaging.models` objects; it never
    touches SQL or repository objects. ``conversations`` and their nested
    ``participants``/``members``/``messages`` are stored together so the
    engine can resolve everything in one dependency-ordered pass.
    """

    conversations: List[ParsedConversation] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    timeline_events: List[ParsedTimelineEvent] = field(default_factory=list)


class MessagingParser(ABC):
    """Base class every application-specific messaging parser must inherit from.

    Subclasses (``WhatsAppParser``, ``TelegramParser``, ``SignalParser``,
    ...) implement only discovery/validation/parsing; storage, dedup, and
    timeline publishing are the framework's responsibility
    (:class:`core.messaging.engine.MessagingEngine`).
    """

    #: Stable key stored in ``messaging_apps.app_key`` (e.g. ``"whatsapp"``).
    app_key: str = "generic"

    #: Human-readable name shown in the UI/registry (e.g. ``"WhatsApp"``).
    display_name: str = "Generic Messaging App"

    #: Android package name(s) this parser recognizes, if applicable.
    package_names: tuple = ()

    @abstractmethod
    def discover(self, context: ParserContext) -> List[ParserSource]:
        """Find candidate data sources for this app within the acquired evidence.

        Must not touch the device -- only ``context.evidence_root`` and
        already-registered evidence rows.
        """
        raise NotImplementedError

    @abstractmethod
    def validate(self, context: ParserContext, source: ParserSource) -> bool:
        """Cheaply confirm a discovered source is actually parseable by this parser."""
        raise NotImplementedError

    @abstractmethod
    def parse(self, context: ParserContext, source: ParserSource) -> ParsedMessagingData:
        """Parse one validated source into framework-native conversations/messages."""
        raise NotImplementedError
