"""Investigation Engine result dataclasses (Phase 7.4).

Only the result shapes that don't already have a per-framework equivalent
live here -- ``UnifiedSearch``/``EvidenceRelationshipEngine``/
``TimelineCorrelation``/``CaseAnalytics`` results. Anything this phase
reuses unchanged from an existing framework (``SystemCorrelationEngine``'s
and ``BrowserCorrelationEngine``'s correlation buckets, which already
return plain ``List[Dict[str, Any]]``) is passed through as-is rather than
re-wrapped in a new model, per the "use existing repositories/engines
only" rule this phase was built under.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class UnifiedSearchResult:
    """One normalized hit from :class:`~core.investigation.search.UnifiedSearch`.

    ``domain`` identifies which framework produced the hit
    (``"messaging"``/``"browser"``/``"system"``/``"evidence"``/``"timeline"``)
    so a caller/UI can route to the right per-framework viewer.
    """

    domain: str
    artifact_type: str
    primary_text: str
    secondary_text: Optional[str]
    event_time: Optional[str]
    case_number: str
    device_uid: str
    evidence_id: Optional[int] = None
    evidence_available: bool = False
    navigation: Dict[str, Any] = field(default_factory=dict)
    raw: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload.pop("raw", None)
        return payload


@dataclass
class UnifiedSearchPage:
    """Paginated, merged search response spanning every requested domain."""

    results: List[UnifiedSearchResult]
    total: int
    total_by_domain: Dict[str, int]
    limit: int
    offset: int


@dataclass
class RelatedArtifact:
    """One artifact, from any framework, that references a given evidence item."""

    domain: str
    artifact_type: str
    primary_text: str
    case_number: str
    device_uid: str
    raw: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload.pop("raw", None)
        return payload


@dataclass
class DuplicateFileGroup:
    """Two or more evidence rows sharing the same content hash."""

    sha256: str
    evidence_ids: List[int]
    file_paths: List[str]
    total_size: int
    count: int

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class EventCluster:
    """Two or more timeline events, from at least ``min_domains`` different
    frameworks, that occurred close together in time."""

    start_time: str
    end_time: str
    domains: List[str]
    event_count: int
    events: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class CaseOverview:
    """Case-wide, cross-framework header stats (device count, evidence
    count, timeline span) -- the top of :class:`~core.investigation.analytics.CaseAnalytics`'s
    dashboard payload."""

    case_number: str
    device_uids: List[str]
    evidence_count: int
    messaging_message_count: int
    browser_artifact_count: int
    system_artifact_count: int
    timeline_event_count: int
    earliest_event_time: Optional[str]
    latest_event_time: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
