"""Abstract base every system parser must implement (Phase 7.3.1 foundation).

This module only defines the contract a platform-specific parser must
satisfy, mirroring ``core/browser/parser_base.py`` and
``core/messaging/parser_base.py``. The first concrete implementation is
:class:`~core.system.parsers.android_system_parser.AndroidSystemParser`
(Phase 7.3.2/7.3.3).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from core.system.models import ParsedSystemSource, SystemTimelineEvent


@dataclass
class ParserContext:
    """Everything a system parser needs to interpret acquired evidence."""

    case_number: str
    device_uid: str
    evidence_root: str
    case_id: Optional[int] = None
    device_id: Optional[int] = None


@dataclass
class ParserSource:
    """One candidate file/artifact discovered by :meth:`SystemParser.discover`."""

    path: str
    description: str = ""
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedSystemData:
    """Full framework-native output of one :meth:`SystemParser.parse` call."""

    sources: List[ParsedSystemSource] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    timeline_events: List[SystemTimelineEvent] = field(default_factory=list)


class SystemParser(ABC):
    """Base class every system-source-specific parser must inherit from.

    Subclasses must be pure: no SQL, no UI, only framework models
    (:mod:`core.system.models`) returned from :meth:`parse`.
    """

    source_key: str = "generic"
    display_name: str = "Generic System Source"
    platform: str = "android"

    @abstractmethod
    def discover(self, context: ParserContext) -> List[ParserSource]:
        raise NotImplementedError

    @abstractmethod
    def validate(self, context: ParserContext, source: ParserSource) -> bool:
        raise NotImplementedError

    @abstractmethod
    def parse(self, context: ParserContext, source: ParserSource) -> ParsedSystemData:
        raise NotImplementedError
