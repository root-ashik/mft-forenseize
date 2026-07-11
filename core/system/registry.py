"""Registry that manages every installed :class:`SystemParser` (mirrors BrowserAppRegistry)."""

from __future__ import annotations

from typing import Dict, List, Optional, Type

from core.system.parser_base import SystemParser


class SystemRegistry:
    """In-memory registry of parser classes/instances, keyed by ``source_key``."""

    def __init__(self) -> None:
        self._parsers: Dict[str, SystemParser] = {}

    def register(self, parser: "SystemParser | Type[SystemParser]") -> SystemParser:
        instance = parser() if isinstance(parser, type) else parser
        if not getattr(instance, "source_key", None):
            raise ValueError("SystemParser subclasses must define a non-empty 'source_key'")
        self._parsers[instance.source_key] = instance
        return instance

    def unregister(self, source_key: str) -> None:
        self._parsers.pop(source_key, None)

    def get(self, source_key: str) -> Optional[SystemParser]:
        return self._parsers.get(source_key)

    def list_registered(self) -> List[SystemParser]:
        return list(self._parsers.values())

    def list_source_keys(self) -> List[str]:
        return list(self._parsers.keys())
