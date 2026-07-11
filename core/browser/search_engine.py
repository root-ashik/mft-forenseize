"""Unified cross-browser search engine (Phase 7.1)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from database.repositories.browser_search_repository import BrowserSearchFilters, BrowserSearchRepository


@dataclass
class BrowserSearchResult:
    artifact_id: int
    artifact_type: str
    application: str
    app_key: str
    profile_id: int
    profile_name: Optional[str]
    primary_text: str
    secondary_text: Optional[str]
    event_time: Optional[str]
    evidence_available: bool
    timeline_available: bool
    case_number: str
    device_uid: str
    evidence_id: Optional[int] = None
    timeline_id: Optional[int] = None
    timeline_dedup_key: Optional[str] = None
    navigation: Dict[str, Any] = field(default_factory=dict)
    raw: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload.pop("raw", None)
        return payload


@dataclass
class BrowserSearchPage:
    results: List[BrowserSearchResult]
    total: int
    limit: int
    offset: int


class UnifiedBrowserSearchEngine:
    """Global browser search across all registered browsers."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.repository = BrowserSearchRepository(db_path)

    def _map_row(self, row: Dict[str, Any]) -> BrowserSearchResult:
        evidence_id = row.get("evidence_id")
        timeline_id = row.get("timeline_id")
        navigation: Dict[str, Any] = {}
        if evidence_id:
            navigation["open_evidence"] = {"evidence_id": evidence_id}
        if timeline_id:
            navigation["open_timeline_event"] = {
                "timeline_id": timeline_id,
                "dedup_key": row.get("timeline_dedup_key"),
            }
        navigation["open_browser_artifact"] = {
            "artifact_type": row.get("artifact_type"),
            "artifact_id": row.get("artifact_id"),
            "app_key": row.get("app_key"),
        }
        return BrowserSearchResult(
            artifact_id=row["artifact_id"],
            artifact_type=row["artifact_type"],
            application=row.get("app_display_name") or row.get("app_key", ""),
            app_key=row.get("app_key", ""),
            profile_id=row.get("profile_id", 0),
            profile_name=row.get("profile_name"),
            primary_text=row.get("primary_text") or "",
            secondary_text=row.get("secondary_text"),
            event_time=row.get("event_time"),
            evidence_available=evidence_id is not None,
            timeline_available=timeline_id is not None,
            case_number=row.get("case_number", ""),
            device_uid=row.get("device_uid", ""),
            evidence_id=evidence_id,
            timeline_id=timeline_id,
            timeline_dedup_key=row.get("timeline_dedup_key"),
            navigation=navigation,
            raw=row,
        )

    def search(
        self,
        filters: Dict[str, Any],
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> BrowserSearchPage:
        parsed = BrowserSearchFilters(**{k: v for k, v in filters.items() if k in BrowserSearchFilters.__annotations__})
        rows = self.repository.search(parsed, limit=limit, offset=offset)
        total = self.repository.count(parsed)
        return BrowserSearchPage(
            results=[self._map_row(row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
        )
