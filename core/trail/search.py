"""Repository-backed trail search facade (Phase 7.5)."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from core.trail.models import TrailSearchPage, TrailSearchResult
from database.repositories.trail_repository import TrailRepository, TrailSearchFilters


class TrailSearch:
    """Search reconstructed forensic trails."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.repository = TrailRepository(db_path)

    def search(self, filters: Dict[str, Any], *, limit: int = 50, offset: int = 0) -> TrailSearchPage:
        parsed = TrailSearchFilters(
            **{key: value for key, value in filters.items() if key in TrailSearchFilters.__annotations__}
        )
        parsed.limit = limit
        parsed.offset = offset
        rows = self.repository.search(parsed)
        total = self.repository.count_trails(parsed)
        return TrailSearchPage(
            results=[self._map_row(row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    @staticmethod
    def _map_row(row: Dict[str, Any]) -> TrailSearchResult:
        related: List[str] = []
        if row.get("related_applications"):
            try:
                related = json.loads(row["related_applications"])
            except (TypeError, ValueError):
                related = []
        primary = row.get("primary_application") or row.get("trail_type", "")
        secondary = ", ".join(related[:3]) if related else None
        return TrailSearchResult(
            trail_id=row["trail_id"],
            trail_type=row["trail_type"],
            start_time=row.get("start_time"),
            end_time=row.get("end_time"),
            primary_application=row.get("primary_application"),
            confidence_score=float(row.get("confidence_score") or 0.0),
            evidence_count=int(row.get("evidence_count") or 0),
            case_number=row["case_number"],
            device_uid=row["device_uid"],
            primary_text=f"{row['trail_type']}: {primary}",
            secondary_text=secondary,
            raw=row,
        )
