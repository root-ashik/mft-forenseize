"""Messaging Framework -- generic infrastructure for every messaging application parser.

Phase 5.1 provides models, parser contract, app registry, storage builders,
search, and :class:`MessagingEngine` as the public facade. Concrete parsers
(WhatsApp, Telegram, Signal, ...) are added in later phases by subclassing
:class:`~core.messaging.parser_base.MessagingParser` and registering with
:class:`~core.messaging.engine.MessagingEngine`.
"""

from core.messaging.app_registry import MessagingAppRegistry
from core.messaging.attachment_manager import AttachmentManager
from core.messaging.conversation_builder import ConversationBuilder, StoredConversationResult, StoredMessagingResult
from core.messaging.engine import MessagingEngine
from core.messaging.models import (
    CONVERSATION_CHANNEL,
    CONVERSATION_GROUP,
    CONVERSATION_PRIVATE,
    Attachment,
    Conversation,
    ConversationMember,
    Message,
    MessageCall,
    MessageLocation,
    MessageReaction,
    Participant,
)
from core.messaging.bootstrap import create_messaging_engine
from core.messaging.errors import (
    CorruptedDatabaseError,
    EncryptedDatabaseError,
    MessagingParserError,
    ParserValidationResult,
    UnsupportedSchemaError,
)
from core.messaging.parser_base import (
    MessagingParser,
    ParsedConversation,
    ParsedMessagingData,
    ParsedTimelineEvent,
    ParserContext,
    ParserSource,
)
from core.messaging.parsers.instagram_parser import InstagramParser
from core.messaging.parsers.messenger_parser import MessengerParser
from core.messaging.parsers.signal_parser import SignalParser
from core.messaging.parsers.telegram_parser import TelegramParser
from core.messaging.parsers.whatsapp_parser import WhatsAppParser
from core.messaging.analytics import CommunicationGraph, MessagingAnalytics
from core.messaging.search import MessagingSearch
from core.messaging.search_engine import MessagingSearchPage, MessagingSearchResult, UnifiedMessagingSearchEngine

__all__ = [
    "Attachment",
    "AttachmentManager",
    "CONVERSATION_CHANNEL",
    "CONVERSATION_GROUP",
    "CONVERSATION_PRIVATE",
    "Conversation",
    "ConversationBuilder",
    "ConversationMember",
    "CorruptedDatabaseError",
    "EncryptedDatabaseError",
    "Message",
    "MessageCall",
    "MessageLocation",
    "MessageReaction",
    "MessagingAppRegistry",
    "MessagingEngine",
    "MessagingParser",
    "MessagingParserError",
    "CommunicationGraph",
    "MessagingAnalytics",
    "MessagingSearch",
    "MessagingSearchPage",
    "MessagingSearchResult",
    "UnifiedMessagingSearchEngine",
    "ParsedConversation",
    "ParsedMessagingData",
    "ParsedTimelineEvent",
    "ParserContext",
    "ParserSource",
    "ParserValidationResult",
    "Participant",
    "StoredConversationResult",
    "StoredMessagingResult",
    "UnsupportedSchemaError",
    "InstagramParser",
    "MessengerParser",
    "SignalParser",
    "TelegramParser",
    "WhatsAppParser",
    "create_messaging_engine",
]
