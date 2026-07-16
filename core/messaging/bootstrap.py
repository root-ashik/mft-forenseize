"""Factory helpers for a ready-to-use :class:`~core.messaging.engine.MessagingEngine`."""

from __future__ import annotations

from typing import Optional

from core.messaging.engine import MessagingEngine
from core.messaging.parsers.instagram_parser import InstagramParser
from core.messaging.parsers.messenger_parser import MessengerParser
from core.messaging.parsers.signal_parser import SignalParser
from core.messaging.parsers.telegram_parser import TelegramParser
from core.messaging.parsers.whatsapp_parser import WhatsAppParser


def create_messaging_engine(db_path: Optional[str] = None) -> MessagingEngine:
    """Return a :class:`MessagingEngine` with built-in parsers registered."""
    engine = MessagingEngine(db_path=db_path)
    engine.register_parser(WhatsAppParser())
    engine.register_parser(TelegramParser())
    engine.messaging_app_repository.register(
        "telegram_x",
        "Telegram X",
        "org.thunderdog.challegram",
    )
    engine.register_parser(SignalParser())
    engine.register_parser(MessengerParser())
    engine.register_parser(InstagramParser())
    return engine
