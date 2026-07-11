"""Evidence integrity validation (Phase 7.9) — read-only, no schema changes."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Set

from database.repositories.conversation_repository import ConversationRepository
from database.repositories.evidence_repository import EvidenceRepository
from database.repositories.message_repository import MessageRepository
from database.repositories.timeline_repository import TimelineRepository
from database.repositories.trail_repository import TrailRepository, TrailSearchFilters


def validate_evidence_integrity(
    case_number: str,
    device_uid: str,
    db_path: Optional[str] = None,
    *,
    integrity_verification: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Verify hashes, duplicates, orphans, and cross-framework linkage."""
    evidence_repo = EvidenceRepository(db_path)
    timeline_repo = TimelineRepository(db_path)
    message_repo = MessageRepository(db_path)
    conversation_repo = ConversationRepository(db_path)
    trail_repo = TrailRepository(db_path)

    rows = evidence_repo.filter(case_number=case_number, device_uid=device_uid, limit=100000)
    evidence_ids = {int(row["id"]) for row in rows if row.get("id") is not None}

    hash_groups: Dict[str, List[int]] = defaultdict(list)
    path_groups: Dict[str, List[int]] = defaultdict(list)
    zero_byte: List[int] = []
    missing_hash: List[int] = []

    for row in rows:
        eid = int(row["id"])
        digest = row.get("sha256") or row.get("hash") or ""
        path = row.get("path") or ""
        if digest:
            hash_groups[digest].append(eid)
        else:
            missing_hash.append(eid)
        if path:
            path_groups[path].append(eid)
        if int(row.get("size") or 0) == 0:
            zero_byte.append(eid)

    duplicate_by_hash = [{"hash": h[:16] + "…", "evidence_ids": ids, "count": len(ids)} for h, ids in hash_groups.items() if len(ids) > 1]
    duplicate_by_path = [{"path": p, "evidence_ids": ids, "count": len(ids)} for p, ids in path_groups.items() if len(ids) > 1]

    timeline_linked: Set[int] = set()
    timeline_count = timeline_repo.count(case_number=case_number, device_uid=device_uid)
    if timeline_count and evidence_ids:
        for eid in list(evidence_ids)[:5000]:
            if timeline_repo.count(case_number=case_number, device_uid=device_uid, evidence_id=eid) > 0:
                timeline_linked.add(eid)

    message_linked: Set[int] = set()
    for app_key in ("whatsapp", "telegram", "signal", "messenger", "instagram"):
        msgs = message_repo.filter(case_number=case_number, device_uid=device_uid, app_key=app_key, limit=5000)
        for msg in msgs:
            if msg.get("evidence_id"):
                message_linked.add(int(msg["evidence_id"]))

    conv_count = conversation_repo.count(case_number=case_number, device_uid=device_uid)
    trail_count = trail_repo.count_trails(TrailSearchFilters(case_number=case_number, device_uid=device_uid))

    verification = integrity_verification or {}
    hash_status = {
        "verified": int(verification.get("verified") or 0),
        "mismatched": len(verification.get("mismatched") or []),
        "missing": len(verification.get("missing") or []),
    }

    orphan_timeline = sorted(evidence_ids - timeline_linked)[:100]
    orphan_parser = sorted(evidence_ids - message_linked)[:100]

    integrity_score = 100
    integrity_score -= min(30, len(duplicate_by_hash) * 5)
    integrity_score -= min(20, hash_status["mismatched"] * 5 + hash_status["missing"] * 5)
    integrity_score -= min(10, len(zero_byte) * 2)
    integrity_score = max(0, integrity_score)

    return {
        "total_evidence": len(rows),
        "hash_verification": hash_status,
        "duplicate_by_hash": duplicate_by_hash,
        "duplicate_by_path": duplicate_by_path,
        "zero_byte_evidence_ids": zero_byte[:100],
        "missing_hash_evidence_ids": missing_hash[:100],
        "timeline_linkage": {
            "timeline_events": timeline_count,
            "evidence_with_timeline": len(timeline_linked),
            "orphan_evidence_ids": orphan_timeline,
            "orphan_count": max(0, len(evidence_ids) - len(timeline_linked)),
        },
        "parser_linkage": {
            "conversations": conv_count,
            "evidence_with_messages": len(message_linked),
            "orphan_evidence_ids": orphan_parser,
            "orphan_count": max(0, len(evidence_ids) - len(message_linked)),
        },
        "trail_linkage": {
            "trail_count": trail_count,
            "linked": trail_count > 0,
        },
        "integrity_score": integrity_score,
    }
