"""Abstract base every browser parser must implement."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from core.browser.models import ParsedBrowserProfile


@dataclass
class ParserContext:
    """Everything a browser parser needs to interpret acquired evidence."""

    case_number: str
    device_uid: str
    evidence_root: str
    case_id: Optional[int] = None
    device_id: Optional[int] = None
    progress_callback: Optional[Callable[..., None]] = None


@dataclass
class ParserSource:
    """One candidate database or artifact discovered by :meth:`BrowserParser.discover`."""

    path: str
    description: str = ""
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedTimelineEvent:
    """One timeline event for :class:`~core.browser.engine.BrowserEngine` to publish."""

    event_type: str
    title: str
    event_timestamp_utc: str
    dedup_key: str
    description: Optional[str] = None
    evidence_id: Optional[int] = None
    artifact_type: str = "browser"
    category: str = "Browser"
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedBrowserData:
    """Full framework-native output of one :meth:`BrowserParser.parse` call."""

    profiles: List[ParsedBrowserProfile] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    timeline_events: List[ParsedTimelineEvent] = field(default_factory=list)


class BrowserParser(ABC):
    """Base class every browser-specific parser must inherit from."""

    app_key: str = "generic"
    display_name: str = "Generic Browser"
    package_names: tuple = ()

    @abstractmethod
    def discover(self, context: ParserContext) -> List[ParserSource]:
        raise NotImplementedError

    @abstractmethod
    def validate(self, context: ParserContext, source: ParserSource) -> bool:
        raise NotImplementedError

    @abstractmethod
    def parse(self, context: ParserContext, source: ParserSource) -> ParsedBrowserData:
        raise NotImplementedError
