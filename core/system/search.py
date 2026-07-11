"""Unified system artifact search facade (Phase 7.3.1 scaffolding).

Repository-driven, no UI, no queries beyond basic scaffolding -- mirrors
:class:`~core.browser.search_engine.UnifiedBrowserSearchEngine` shape so a
future parser's artifacts are searchable without redesigning this facade.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from database.repositories.system_search_repository import SystemSearchFilters, SystemSearchRepository


@dataclass
class SystemSearchResult:
    artifact_id: int
    artifact_type: str
    source_key: str
    source_id: int
    primary_text: str
    secondary_text: Optional[str]
    event_time: Optional[str]
    evidence_available: bool
    case_number: str
    device_uid: str
    evidence_id: Optional[int] = None
    navigation: Dict[str, Any] = field(default_factory=dict)
    raw: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload.pop("raw", None)
        return payload


@dataclass
class SystemSearchPage:
    results: List[SystemSearchResult]
    total: int
    limit: int
    offset: int


class SystemSearch:
    """Cross-artifact-type search over the System Framework tables."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.repository = SystemSearchRepository(db_path)

    def _map_row(self, row: Dict[str, Any]) -> SystemSearchResult:
        evidence_id = row.get("evidence_id")
        navigation: Dict[str, Any] = {}
        if evidence_id:
            navigation["open_evidence"] = {"evidence_id": evidence_id}
        navigation["open_system_artifact"] = {
            "artifact_type": row.get("artifact_type"),
            "artifact_id": row.get("artifact_id"),
            "source_key": row.get("source_key"),
        }
        return SystemSearchResult(
            artifact_id=row["artifact_id"],
            artifact_type=row["artifact_type"],
            source_key=row.get("source_key", ""),
            source_id=row.get("source_id", 0),
            primary_text=row.get("primary_text") or "",
            secondary_text=row.get("secondary_text"),
            event_time=row.get("event_time"),
            evidence_available=evidence_id is not None,
            case_number=row.get("case_number", ""),
            device_uid=row.get("device_uid", ""),
            evidence_id=evidence_id,
            navigation=navigation,
            raw=row,
        )

    def search(
        self,
        filters: Dict[str, Any],
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> SystemSearchPage:
        parsed = SystemSearchFilters(**{k: v for k, v in filters.items() if k in SystemSearchFilters.__annotations__})
        rows = self.repository.search(parsed, limit=limit, offset=offset)
        total = self.repository.count(parsed)
        return SystemSearchPage(
            results=[self._map_row(row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
        )
