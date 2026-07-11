"""WhatsApp messaging parsers."""

from core.messaging.parsers.instagram_parser import InstagramParser
from core.messaging.parsers.messenger_parser import MessengerParser
from core.messaging.parsers.signal_parser import SignalParser
from core.messaging.parsers.telegram_parser import TelegramParser
from core.messaging.parsers.whatsapp_parser import WhatsAppParser

__all__ = ["WhatsAppParser", "TelegramParser", "SignalParser", "MessengerParser", "InstagramParser"]
