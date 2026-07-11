"""Registry that manages every installed :class:`MessagingParser`.

Adding a new messaging application in the future should require only
registering its parser here (or with a
:class:`~core.messaging.engine.MessagingEngine` instance) -- no changes
to the database schema, the engine, or any other framework module.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Type

from core.messaging.parser_base import MessagingParser


class MessagingAppRegistry:
    """In-memory registry of parser classes/instances, keyed by ``app_key``."""

    def __init__(self) -> None:
        self._parsers: Dict[str, MessagingParser] = {}

    def register(self, parser: "MessagingParser | Type[MessagingParser]") -> MessagingParser:
        """Register a parser instance (or class, which is instantiated with no args).

        Registering the same ``app_key`` again replaces the previous
        registration -- useful for tests and for a future "reload
        parsers" workflow, without needing a separate unregister step.
        """
        instance = parser() if isinstance(parser, type) else parser
        if not getattr(instance, "app_key", None):
            raise ValueError("MessagingParser subclasses must define a non-empty 'app_key'")
        self._parsers[instance.app_key] = instance
        return instance

    def unregister(self, app_key: str) -> None:
        self._parsers.pop(app_key, None)

    def get(self, app_key: str) -> Optional[MessagingParser]:
        return self._parsers.get(app_key)

    def is_registered(self, app_key: str) -> bool:
        return app_key in self._parsers

    def list_registered(self) -> List[MessagingParser]:
        return list(self._parsers.values())

    def list_app_keys(self) -> List[str]:
        return list(self._parsers.keys())
