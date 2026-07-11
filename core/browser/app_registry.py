"""Registry that manages every installed :class:`BrowserParser`."""

from __future__ import annotations

from typing import Dict, List, Optional, Type

from core.browser.parser_base import BrowserParser


class BrowserAppRegistry:
    """In-memory registry of parser classes/instances, keyed by ``app_key``."""

    def __init__(self) -> None:
        self._parsers: Dict[str, BrowserParser] = {}

    def register(self, parser: "BrowserParser | Type[BrowserParser]") -> BrowserParser:
        instance = parser() if isinstance(parser, type) else parser
        if not getattr(instance, "app_key", None):
            raise ValueError("BrowserParser subclasses must define a non-empty 'app_key'")
        self._parsers[instance.app_key] = instance
        return instance

    def unregister(self, app_key: str) -> None:
        self._parsers.pop(app_key, None)

    def get(self, app_key: str) -> Optional[BrowserParser]:
        return self._parsers.get(app_key)

    def list_registered(self) -> List[BrowserParser]:
        return list(self._parsers.values())

    def list_app_keys(self) -> List[str]:
        return list(self._parsers.keys())
