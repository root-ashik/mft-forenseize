"""Evidence reverse-lookup and cross-framework duplicate detection (Phase 7.4).

Two things no existing module provides today:

1. Given one ``evidence_id``, find every artifact across Messaging,
   Browser, and System (plus any linked timeline events) that references
   it -- today each framework can only be searched independently by
   ``evidence_id`` (they already support that filter), nothing combines
   the three.
2. Given a case, find evidence files that are byte-for-byte duplicates of
   each other (same ``sha256``) -- ``EvidenceRepository`` stores the hash
   on every row but nothing groups by it today.

Both are pure Python aggregation over rows already returned by existing
repository/engine methods -- no new SQL, no new repository.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Optional

from core.browser.search_engine import UnifiedBrowserSearchEngine
from core.investigation.models import DuplicateFileGroup, RelatedArtifact
from core.messaging.search_engine import UnifiedMessagingSearchEngine
from core.system.search import SystemSearch
from core.timeline.engine import TimelineEngine
from database.repositories.evidence_repository import EvidenceRepository
from database.repositories.messaging_search_repository import MessagingSearchFilters

#: How many hits to pull per domain when reverse-looking-up one
#: evidence_id -- generous enough that a single evidence item referenced
#: by many messages/artifacts is never silently truncated in practice.
_RELATED_ARTIFACT_FETCH_LIMIT = 500


class EvidenceRelationshipEngine:
    """Reverse-lookup an evidence item's cross-framework references and find duplicate files."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self._evidence = EvidenceRepository(db_path)
        self._messaging = UnifiedMessagingSearchEngine(db_path)
        self._browser = UnifiedBrowserSearchEngine(db_path)
        self._system = SystemSearch(db_path)
        self._timeline = TimelineEngine(db_path)

    def related_artifacts(
        self,
        evidence_id: int,
        case_number: str,
        device_uid: Optional[str] = None,
    ) -> List[RelatedArtifact]:
        """Every artifact, across every framework, that references ``evidence_id``."""
        related: List[RelatedArtifact] = []

        messaging_filters = {
            key: value
            for key, value in {"case_number": case_number, "device_uid": device_uid, "evidence_id": evidence_id}.items()
            if key in MessagingSearchFilters.__annotations__
        }
        for result in self._messaging.search(messaging_filters, limit=_RELATED_ARTIFACT_FETCH_LIMIT).results:
            related.append(
                RelatedArtifact(
                    domain="messaging",
                    artifact_type="message",
                    primary_text=result.message_preview,
                    case_number=result.case_number,
                    device_uid=result.device_uid,
                    raw=result.raw,
                )
            )

        browser_page = self._browser.search(
            {"case_number": case_number, "device_uid": device_uid, "evidence_id": evidence_id},
            limit=_RELATED_ARTIFACT_FETCH_LIMIT,
        )
        for result in browser_page.results:
            related.append(
                RelatedArtifact(
                    domain="browser",
                    artifact_type=result.artifact_type,
                    primary_text=result.primary_text,
                    case_number=result.case_number,
                    device_uid=result.device_uid,
                    raw=result.raw,
                )
            )

        system_page = self._system.search(
            {"case_number": case_number, "device_uid": device_uid, "evidence_id": evidence_id},
            limit=_RELATED_ARTIFACT_FETCH_LIMIT,
        )
        for result in system_page.results:
            related.append(
                RelatedArtifact(
                    domain="system",
                    artifact_type=result.artifact_type,
                    primary_text=result.primary_text,
                    case_number=result.case_number,
                    device_uid=result.device_uid,
                    raw=result.raw,
                )
            )

        timeline_rows = self._timeline.search(
            case_number=case_number, device_uid=device_uid, evidence_id=evidence_id, limit=_RELATED_ARTIFACT_FETCH_LIMIT
        )
        for row in timeline_rows:
            related.append(
                RelatedArtifact(
                    domain="timeline",
                    artifact_type=row.get("event_type") or "timeline_event",
                    primary_text=row.get("title") or "",
                    case_number=row.get("case_number", case_number),
                    device_uid=row.get("device_uid", device_uid or ""),
                    raw=row,
                )
            )

        return related

    def duplicate_files(self, case_number: str, device_uid: Optional[str] = None) -> List[DuplicateFileGroup]:
        """Evidence rows that share the same ``sha256`` -- grouped, not deduplicated away.

        Groups purely in Python from :meth:`EvidenceRepository.filter`'s
        already-returned rows (no aggregation SQL exists or is added).
        """
        rows = self._evidence.filter(case_number=case_number, device_uid=device_uid, limit=None)
        by_hash: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for row in rows:
            sha256 = row.get("sha256")
            if sha256:
                by_hash[sha256].append(row)

        groups: List[DuplicateFileGroup] = []
        for sha256, group_rows in by_hash.items():
            if len(group_rows) < 2:
                continue
            evidence_ids = [row.get("id") for row in group_rows]
            file_paths = [row.get("path") or row.get("destination_path") or row.get("filename") or "" for row in group_rows]
            total_size = sum(int(row.get("size") or 0) for row in group_rows)
            groups.append(
                DuplicateFileGroup(
                    sha256=sha256,
                    evidence_ids=evidence_ids,
                    file_paths=file_paths,
                    total_size=total_size,
                    count=len(group_rows),
                )
            )
        groups.sort(key=lambda group: group.count, reverse=True)
        return groups
