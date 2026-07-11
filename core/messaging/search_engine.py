"""Unified cross-application messaging search engine (Phase 6.2).

Investigators query one API without choosing WhatsApp vs Telegram.
Results include navigation hints for existing Conversation, Timeline,
and Evidence viewers — no duplicated UI logic.
"""

from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Union

from database.repositories.messaging_search_repository import MessagingSearchFilters, MessagingSearchRepository


@dataclass
class MessagingSearchResult:
    """One normalized search hit with viewer navigation hints."""

    message_id: int
    application: str
    app_key: str
    conversation_id: int
    conversation_name: Optional[str]
    sender: Optional[str]
    timestamp_utc: str
    message_preview: str
    message_type: str
    evidence_available: bool
    timeline_available: bool
    case_number: str
    device_uid: str
    external_message_id: Optional[str] = None
    sender_profile_id: Optional[str] = None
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
class MessagingSearchPage:
    """Paginated search response."""

    results: List[MessagingSearchResult]
    total: int
    limit: int
    offset: int


class UnifiedMessagingSearchEngine:
    """Global messaging search across all registered applications."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.repository = MessagingSearchRepository(db_path)

    @staticmethod
    def _preview(body: Optional[str], limit: int = 160) -> str:
        text = (body or "").strip()
        if len(text) <= limit:
            return text
        return text[: limit - 3] + "..."

    @staticmethod
    def _timeline_dedup_key(app_key: str, conversation_id: int, external_message_id: Optional[str]) -> Optional[str]:
        if not external_message_id:
            return None
        return f"messaging:{app_key}:{conversation_id}:{external_message_id}"

    def _map_row(self, row: Dict[str, Any]) -> MessagingSearchResult:
        evidence_id = row.get("message_evidence_id") or row.get("attachment_evidence_id")
        timeline_dedup_key = row.get("timeline_dedup_key") or self._timeline_dedup_key(
            row.get("app_key", ""),
            int(row["conversation_id"]),
            row.get("external_message_id"),
        )
        timeline_available = bool(row.get("timeline_id") or timeline_dedup_key)
        navigation: Dict[str, Any] = {
            "open_conversation": {"conversation_id": row["conversation_id"]},
        }
        if timeline_dedup_key:
            navigation["open_timeline_event"] = {
                "dedup_key": timeline_dedup_key,
                "timeline_id": row.get("timeline_id"),
            }
        if evidence_id:
            navigation["open_evidence"] = {"evidence_id": evidence_id}

        return MessagingSearchResult(
            message_id=int(row["message_id"]),
            application=row.get("app_display_name") or row.get("app_key", ""),
            app_key=row.get("app_key", ""),
            conversation_id=int(row["conversation_id"]),
            conversation_name=row.get("conversation_name"),
            sender=row.get("sender_name") or row.get("sender_profile_id"),
            timestamp_utc=row.get("timestamp_utc", ""),
            message_preview=self._preview(row.get("body")),
            message_type=row.get("message_type", "text"),
            evidence_available=evidence_id is not None,
            timeline_available=timeline_available,
            case_number=row.get("case_number", ""),
            device_uid=row.get("device_uid", ""),
            external_message_id=row.get("external_message_id"),
            sender_profile_id=row.get("sender_profile_id"),
            evidence_id=evidence_id,
            timeline_id=row.get("timeline_id"),
            timeline_dedup_key=timeline_dedup_key,
            navigation=navigation,
            raw=row,
        )

    def build_filters(self, **kwargs: Any) -> MessagingSearchFilters:
        return MessagingSearchFilters(**kwargs)

    def search(
        self,
        filters: Union[MessagingSearchFilters, Dict[str, Any], None] = None,
        *,
        limit: int = 50,
        offset: int = 0,
        order_by: str = "timestamp_utc DESC",
    ) -> MessagingSearchPage:
        """Run a global cross-app message search."""
        resolved = filters if isinstance(filters, MessagingSearchFilters) else MessagingSearchFilters(**(filters or {}))
        rows = self.repository.search_messages(resolved, limit=limit, offset=offset, order_by=order_by)
        total = self.repository.count_messages(resolved)
        return MessagingSearchPage(
            results=[self._map_row(row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    def search_conversations(
        self,
        filters: Union[MessagingSearchFilters, Dict[str, Any], None] = None,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        resolved = filters if isinstance(filters, MessagingSearchFilters) else MessagingSearchFilters(**(filters or {}))
        return self.repository.search_conversations(resolved, limit=limit, offset=offset)

    def search_participants(
        self,
        filters: Union[MessagingSearchFilters, Dict[str, Any], None] = None,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        resolved = filters if isinstance(filters, MessagingSearchFilters) else MessagingSearchFilters(**(filters or {}))
        return self.repository.search_participants(resolved, limit=limit, offset=offset)

    def count(self, filters: Union[MessagingSearchFilters, Dict[str, Any], None] = None) -> int:
        resolved = filters if isinstance(filters, MessagingSearchFilters) else MessagingSearchFilters(**(filters or {}))
        return self.repository.count_messages(resolved)

    def iter_results(
        self,
        filters: Union[MessagingSearchFilters, Dict[str, Any], None] = None,
        *,
        batch_size: int = 1000,
        order_by: str = "timestamp_utc DESC",
    ) -> Iterator[MessagingSearchResult]:
        """Stream search hits in batches without loading the full result set."""
        resolved = filters if isinstance(filters, MessagingSearchFilters) else MessagingSearchFilters(**(filters or {}))
        for batch in self.repository.iter_messages(resolved, batch_size=batch_size, order_by=order_by):
            for row in batch:
                yield self._map_row(row)

    def export_results_json(
        self,
        destination: Union[str, Path],
        filters: Union[MessagingSearchFilters, Dict[str, Any], None] = None,
        *,
        batch_size: int = 1000,
    ) -> Dict[str, Any]:
        path = Path(destination)
        count = 0
        with path.open("w", encoding="utf-8") as handle:
            handle.write("[")
            first = True
            for result in self.iter_results(filters, batch_size=batch_size):
                if not first:
                    handle.write(",")
                json.dump(result.to_dict(), handle)
                first = False
                count += 1
            handle.write("]")
        return {"path": str(path), "exported": count, "format": "json"}

    def export_results_csv(
        self,
        destination: Union[str, Path],
        filters: Union[MessagingSearchFilters, Dict[str, Any], None] = None,
        *,
        batch_size: int = 1000,
    ) -> Dict[str, Any]:
        path = Path(destination)
        fieldnames = [
            "message_id",
            "application",
            "app_key",
            "conversation_id",
            "conversation_name",
            "sender",
            "timestamp_utc",
            "message_preview",
            "message_type",
            "evidence_available",
            "timeline_available",
            "evidence_id",
            "timeline_dedup_key",
        ]
        count = 0
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for result in self.iter_results(filters, batch_size=batch_size):
                writer.writerow(
                    {
                        "message_id": result.message_id,
                        "application": result.application,
                        "app_key": result.app_key,
                        "conversation_id": result.conversation_id,
                        "conversation_name": result.conversation_name,
                        "sender": result.sender,
                        "timestamp_utc": result.timestamp_utc,
                        "message_preview": result.message_preview,
                        "message_type": result.message_type,
                        "evidence_available": result.evidence_available,
                        "timeline_available": result.timeline_available,
                        "evidence_id": result.evidence_id,
                        "timeline_dedup_key": result.timeline_dedup_key,
                    }
                )
                count += 1
        return {"path": str(path), "exported": count, "format": "csv"}
