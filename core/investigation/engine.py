"""Public facade for the Investigation Engine (Phase 7.4).

``InvestigationEngine`` is pure composition -- it mounts the five Phase
7.4 sub-facades exactly the way :class:`~core.system.engine.SystemEngine`/
:class:`~core.browser.engine.BrowserEngine`/:class:`~core.messaging.engine.MessagingEngine`
mount their own ``.search``/``.analytics``/``.correlation``, just one level
up (across every framework instead of within one). It never parses,
stores, or publishes anything itself: Investigation Engine is entirely
read-only, built only from data every other framework already acquired,
parsed, and persisted.
"""

from __future__ import annotations

from typing import Optional

from core.investigation.analytics import CaseAnalytics
from core.investigation.correlation import CorrelationEngine
from core.investigation.evidence_relationships import EvidenceRelationshipEngine
from core.investigation.search import UnifiedSearch
from core.investigation.timeline_correlation import TimelineCorrelation


class InvestigationEngine:
    """Unified, read-only entry point across Messaging, Browser, System, Evidence, and Timeline."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.search = UnifiedSearch(db_path)
        self.analytics = CaseAnalytics(db_path)
        self.correlation = CorrelationEngine(db_path)
        self.evidence_relationships = EvidenceRelationshipEngine(db_path)
        self.timeline_correlation = TimelineCorrelation(db_path)
