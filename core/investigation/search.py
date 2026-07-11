"""Federated cross-framework search facade (Phase 7.4).

``UnifiedSearch`` never runs SQL of its own -- it delegates the exact same
filter dict to whichever existing per-framework search facade already
supports the requested domain (:class:`~core.messaging.search_engine.UnifiedMessagingSearchEngine`,
:class:`~core.browser.search_engine.UnifiedBrowserSearchEngine`,
:class:`~core.system.search.SystemSearch`), plus
:class:`~database.repositories.evidence_repository.EvidenceRepository` and
:class:`~core.timeline.engine.TimelineEngine` for the two domains that
don't have a dedicated "search engine" class, and normalizes every hit
into one shared :class:`~core.investigation.models.UnifiedSearchResult`
shape.

Because each domain is queried (and paginated) independently before being
merged in Python, this is a best-effort federated merge, not a true
single-index paginator: for each requested domain, up to ``limit + offset``
rows are fetched, the merged set is sorted by ``event_time`` descending,
then sliced to the caller's page. That is the right trade-off for a
per-case investigation (hundreds to low thousands of rows per domain), not
for a search index at web scale -- see ``FORENSIC_ARCHITECTURE.md``'s
Phase 7.4 technical-debt note if that ever needs to change.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from core.investigation.models import UnifiedSearchPage, UnifiedSearchResult
from core.messaging.search_engine import UnifiedMessagingSearchEngine
from core.browser.search_engine import UnifiedBrowserSearchEngine
from core.system.search import SystemSearch
from core.timeline.engine import TimelineEngine
from database.repositories.evidence_repository import EvidenceRepository
from database.repositories.messaging_search_repository import MessagingSearchFilters

#: Every domain :class:`UnifiedSearch` knows how to query, in the default
#: (unscoped) search order.
ALL_DOMAINS: tuple = ("messaging", "browser", "system", "evidence", "timeline")

#: Generic filter keys every per-framework filter dataclass shares (case
#: number, device, keyword, evidence linkage, date range) -- see each
#: framework's own ``*SearchFilters`` dataclass for its full field list.
_COMMON_FILTER_KEYS = ("case_number", "device_uid", "keyword", "evidence_id", "date_from", "date_to")


class UnifiedSearch:
    """Search Messaging, Browser, System, Evidence, and Timeline in one call."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self._messaging = UnifiedMessagingSearchEngine(db_path)
        self._browser = UnifiedBrowserSearchEngine(db_path)
        self._system = SystemSearch(db_path)
        self._evidence = EvidenceRepository(db_path)
        self._timeline = TimelineEngine(db_path)

    # -- per-domain hit -> UnifiedSearchResult normalization -----------------

    @staticmethod
    def _from_messaging(result: Any) -> UnifiedSearchResult:
        return UnifiedSearchResult(
            domain="messaging",
            artifact_type="message",
            primary_text=result.message_preview,
            secondary_text=result.conversation_name or result.sender,
            event_time=result.timestamp_utc,
            case_number=result.case_number,
            device_uid=result.device_uid,
            evidence_id=result.evidence_id,
            evidence_available=result.evidence_available,
            navigation=result.navigation,
            raw=result.raw,
        )

    @staticmethod
    def _from_browser(result: Any) -> UnifiedSearchResult:
        return UnifiedSearchResult(
            domain="browser",
            artifact_type=result.artifact_type,
            primary_text=result.primary_text,
            secondary_text=result.secondary_text,
            event_time=result.event_time,
            case_number=result.case_number,
            device_uid=result.device_uid,
            evidence_id=result.evidence_id,
            evidence_available=result.evidence_available,
            navigation=result.navigation,
            raw=result.raw,
        )

    @staticmethod
    def _from_system(result: Any) -> UnifiedSearchResult:
        return UnifiedSearchResult(
            domain="system",
            artifact_type=result.artifact_type,
            primary_text=result.primary_text,
            secondary_text=result.secondary_text,
            event_time=result.event_time,
            case_number=result.case_number,
            device_uid=result.device_uid,
            evidence_id=result.evidence_id,
            evidence_available=result.evidence_available,
            navigation=result.navigation,
            raw=result.raw,
        )

    @staticmethod
    def _from_evidence(row: Dict[str, Any]) -> UnifiedSearchResult:
        evidence_id = row.get("id")
        return UnifiedSearchResult(
            domain="evidence",
            artifact_type=row.get("category") or "evidence",
            primary_text=row.get("filename") or row.get("path") or "",
            secondary_text=row.get("category"),
            event_time=row.get("acquired_time") or row.get("created_time") or row.get("modified_time"),
            case_number=row.get("case_number", ""),
            device_uid=row.get("device_uid", ""),
            evidence_id=evidence_id,
            evidence_available=True,
            navigation={"open_evidence": {"evidence_id": evidence_id}},
            raw=row,
        )

    @staticmethod
    def _from_timeline(row: Dict[str, Any]) -> UnifiedSearchResult:
        evidence_id = row.get("evidence_id")
        navigation: Dict[str, Any] = {
            "open_timeline_event": {"timeline_id": row.get("timeline_id"), "dedup_key": row.get("dedup_key")}
        }
        if evidence_id:
            navigation["open_evidence"] = {"evidence_id": evidence_id}
        return UnifiedSearchResult(
            domain="timeline",
            artifact_type=row.get("event_type") or row.get("category") or "timeline_event",
            primary_text=row.get("title") or "",
            secondary_text=row.get("description"),
            event_time=row.get("event_timestamp_utc"),
            case_number=row.get("case_number", ""),
            device_uid=row.get("device_uid", ""),
            evidence_id=evidence_id,
            evidence_available=evidence_id is not None,
            navigation=navigation,
            raw=row,
        )

    # -- per-domain fetch ------------------------------------------------

    def _search_messaging(self, filters: Dict[str, Any], fetch: int) -> "tuple[List[UnifiedSearchResult], int]":
        # Unlike Browser/System's ``search()``, ``UnifiedMessagingSearchEngine.search()``
        # builds ``MessagingSearchFilters(**filters)`` directly (no internal
        # unknown-key filtering), so unsupported keys must be dropped first.
        known = {key: value for key, value in filters.items() if key in MessagingSearchFilters.__annotations__}
        page = self._messaging.search(known, limit=fetch, offset=0)
        return [self._from_messaging(result) for result in page.results], page.total

    def _search_browser(self, filters: Dict[str, Any], fetch: int) -> "tuple[List[UnifiedSearchResult], int]":
        page = self._browser.search(dict(filters), limit=fetch, offset=0)
        return [self._from_browser(result) for result in page.results], page.total

    def _search_system(self, filters: Dict[str, Any], fetch: int) -> "tuple[List[UnifiedSearchResult], int]":
        page = self._system.search(dict(filters), limit=fetch, offset=0)
        return [self._from_system(result) for result in page.results], page.total

    def _search_evidence(self, filters: Dict[str, Any], fetch: int) -> "tuple[List[UnifiedSearchResult], int]":
        query = filters.get("keyword")
        evidence_id = filters.get("evidence_id")
        if evidence_id is not None:
            row = self._evidence.find_by_id(evidence_id)
            case_number = filters.get("case_number")
            if row and case_number and row.get("case_number") != case_number:
                row = None
            rows = [row] if row else []
            return [self._from_evidence(row) for row in rows], len(rows)
        rows = self._evidence.filter(
            case_number=filters.get("case_number"),
            device_uid=filters.get("device_uid"),
            query=query,
            date_from=filters.get("date_from"),
            date_to=filters.get("date_to"),
            limit=fetch,
        )
        total = self._evidence.count(
            case_number=filters.get("case_number"),
            device_uid=filters.get("device_uid"),
            query=query,
            date_from=filters.get("date_from"),
            date_to=filters.get("date_to"),
        )
        return [self._from_evidence(row) for row in rows], total

    def _search_timeline(self, filters: Dict[str, Any], fetch: int) -> "tuple[List[UnifiedSearchResult], int]":
        kwargs: Dict[str, Any] = {}
        if filters.get("evidence_id") is not None:
            kwargs["evidence_id"] = filters["evidence_id"]
        if filters.get("date_from"):
            kwargs["date_from"] = filters["date_from"]
        if filters.get("date_to"):
            kwargs["date_to"] = filters["date_to"]
        if filters.get("keyword"):
            kwargs["keyword"] = filters["keyword"]
        rows = self._timeline.search(
            case_number=filters.get("case_number"), device_uid=filters.get("device_uid"), limit=fetch, **kwargs
        )
        total = self._timeline.count(case_number=filters.get("case_number"), device_uid=filters.get("device_uid"), **kwargs)
        return [self._from_timeline(row) for row in rows], total

    _DOMAIN_HANDLERS = {
        "messaging": _search_messaging,
        "browser": _search_browser,
        "system": _search_system,
        "evidence": _search_evidence,
        "timeline": _search_timeline,
    }

    # -- public API -----------------------------------------------------

    def search(
        self,
        filters: Dict[str, Any],
        *,
        limit: int = 50,
        offset: int = 0,
        domains: Optional[Sequence[str]] = None,
    ) -> UnifiedSearchPage:
        """Search every requested domain and return one merged, sorted page.

        ``filters`` uses the common field names every per-framework filter
        dataclass shares (see :data:`_COMMON_FILTER_KEYS`) -- unsupported
        keys for a given domain are simply ignored by that domain's own
        filter dataclass, exactly as each per-framework search facade
        already does internally.
        """
        selected = tuple(domains) if domains else ALL_DOMAINS
        fetch = limit + offset
        merged: List[UnifiedSearchResult] = []
        total_by_domain: Dict[str, int] = {}

        for domain in selected:
            handler = self._DOMAIN_HANDLERS.get(domain)
            if handler is None:
                continue
            hits, total = handler(self, filters, fetch)
            merged.extend(hits)
            total_by_domain[domain] = total

        merged.sort(key=lambda hit: hit.event_time or "", reverse=True)
        page = merged[offset : offset + limit]

        return UnifiedSearchPage(
            results=page,
            total=sum(total_by_domain.values()),
            total_by_domain=total_by_domain,
            limit=limit,
            offset=offset,
        )
