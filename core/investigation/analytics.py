"""Case-level analytics facade (Phase 7.4).

``CaseAnalytics`` never aggregates raw rows itself -- it combines the
``summary()``/``overall_summary()`` payloads each framework's own analytics
class already computes (:class:`~core.messaging.analytics.MessagingAnalytics`,
:class:`~core.browser.analytics.BrowserAnalytics`,
:class:`~core.system.analytics.SystemAnalytics`) with a small case-wide
header (:class:`~core.investigation.models.CaseOverview`) built from
existing repository ``count()``/``filter()`` calls -- no new SQL anywhere.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from core.browser.analytics import BrowserAnalytics
from core.browser.search_engine import UnifiedBrowserSearchEngine
from core.investigation.models import CaseOverview
from core.messaging.analytics import MessagingAnalytics
from core.system.analytics import SystemAnalytics
from core.system.search import SystemSearch
from core.timeline.engine import TimelineEngine
from database.repositories.evidence_repository import EvidenceRepository
from database.repositories.message_repository import MessageRepository


class CaseAnalytics:
    """Case-wide dashboard payload combining every framework's own analytics."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self._messaging_analytics = MessagingAnalytics(db_path)
        self._browser_analytics = BrowserAnalytics(db_path)
        self._system_analytics = SystemAnalytics(db_path)
        self._evidence_repository = EvidenceRepository(db_path)
        self._message_repository = MessageRepository(db_path)
        self._browser_search = UnifiedBrowserSearchEngine(db_path)
        self._system_search = SystemSearch(db_path)
        self._timeline = TimelineEngine(db_path)

    def case_overview(self, case_number: str, device_uid: Optional[str] = None) -> CaseOverview:
        """Case-wide header stats -- device count, evidence count, per-framework
        artifact totals, and the timeline's overall time span."""
        device_uids = [device_uid] if device_uid else self._evidence_repository.list_distinct_device_uids(case_number)

        evidence_count = self._evidence_repository.count(case_number=case_number, device_uid=device_uid)
        messaging_message_count = self._message_repository.count(case_number=case_number, device_uid=device_uid)
        browser_artifact_count = self._browser_search.search(
            {"case_number": case_number, "device_uid": device_uid}, limit=1
        ).total
        system_artifact_count = self._system_search.search(
            {"case_number": case_number, "device_uid": device_uid}, limit=1
        ).total
        timeline_event_count = self._timeline.count(case_number=case_number, device_uid=device_uid)

        earliest_event_time: Optional[str] = None
        latest_event_time: Optional[str] = None
        if timeline_event_count:
            earliest = self._timeline.search(
                case_number=case_number, device_uid=device_uid, order_by="event_timestamp_utc ASC", limit=1
            )
            latest = self._timeline.search(
                case_number=case_number, device_uid=device_uid, order_by="event_timestamp_utc DESC", limit=1
            )
            earliest_event_time = earliest[0]["event_timestamp_utc"] if earliest else None
            latest_event_time = latest[0]["event_timestamp_utc"] if latest else None

        return CaseOverview(
            case_number=case_number,
            device_uids=device_uids,
            evidence_count=evidence_count,
            messaging_message_count=messaging_message_count,
            browser_artifact_count=browser_artifact_count,
            system_artifact_count=system_artifact_count,
            timeline_event_count=timeline_event_count,
            earliest_event_time=earliest_event_time,
            latest_event_time=latest_event_time,
        )

    def overall_summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        """One case-wide dashboard payload: overview header + every framework's own summary."""
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "overview": self.case_overview(case_number, device_uid).to_dict(),
            "messaging_summary": self._messaging_analytics.summary(case_number, device_uid),
            "browser_summary": self._browser_analytics.summary(case_number, device_uid),
            "system_summary": self._system_analytics.overall_summary(case_number, device_uid),
        }

    def summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        """Alias for :meth:`overall_summary`, matching ``SystemAnalytics``'s convention."""
        return self.overall_summary(case_number, device_uid)
