"""Recommend acquisition and parsing strategy from classified sources."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.chat_intelligence.artifact_classifier import (
    SOURCE_ENCRYPTED_BACKUP,
    SOURCE_EXPORT,
    SOURCE_LIVE_DATABASE,
    SOURCE_MEDIA,
    SOURCE_SQLITE,
    SOURCE_WAL,
    ClassifiedSource,
)
from core.chat_intelligence.recoverability_engine import compute_recoverability_score
from core.chat_intelligence.source_priority import rank_sources


def recommend_strategy(
    app_key: str,
    sources: List[ClassifiedSource],
    *,
    display_name: str = "",
) -> Dict[str, Any]:
    """Build strategy recommendation from acquired and discovered sources."""
    acquired_ranked = rank_sources(sources, acquired_only=True)
    all_ranked = rank_sources(sources, acquired_only=False)
    score, recoverability = compute_recoverability_score(sources)

    acquired_types = {s.source_type for s in sources if s.acquired}
    discovered_available = {s.source_type for s in sources if s.available and not s.acquired}

    steps: List[str] = []
    components: List[str] = []
    reason_parts: List[str] = []

    has_sqlite = SOURCE_SQLITE in acquired_types
    has_wal = SOURCE_WAL in acquired_types
    has_export = SOURCE_EXPORT in acquired_types
    has_encrypted = SOURCE_ENCRYPTED_BACKUP in acquired_types
    has_media = SOURCE_MEDIA in acquired_types

    live_db_unavailable = SOURCE_SQLITE not in acquired_types and (
        SOURCE_LIVE_DATABASE in discovered_available
        or any("sandbox" in (s.reason or "").lower() for s in sources if s.source_type == SOURCE_LIVE_DATABASE)
    )

    if has_sqlite and has_wal:
        components = ["SQLite + WAL"]
        steps.append("Parse acquired SQLite database with WAL sidecar")
        reason_parts.append("Plaintext database and WAL acquired")
    elif has_sqlite:
        components = ["SQLite"]
        steps.append("Parse acquired SQLite database")
        reason_parts.append("Plaintext database acquired")
    elif has_export:
        components = ["Export"]
        steps.append("Normalize investigator export through export parser")
        reason_parts.append("Chat export file acquired")
    elif has_encrypted and has_media:
        components = ["Encrypted Backup", "Media"]
        steps.append("Catalog encrypted backup (do not assume decryption)")
        steps.append("Catalog media for attachment correlation")
        reason_parts.append("Live DB unavailable; encrypted backup and media present")
    elif has_encrypted:
        components = ["Encrypted Backup"]
        steps.append("Catalog encrypted backup only — parsing blocked")
        reason_parts.append("Encrypted backup acquired without plaintext database")
    elif has_media:
        components = ["Media"]
        steps.append("Catalog media; partial chat reconstruction only")
        reason_parts.append("Media-only acquisition")
    else:
        components = ["None"]
        steps.append("No actionable chat source — re-run acquisition or supply export")
        reason_parts.append("No acquired messaging sources")

    if live_db_unavailable and not has_sqlite:
        steps.insert(0, "Live database unavailable (sandbox restricted)")
        reason_parts.insert(0, "Sandbox blocked live database access")

    if has_media and components != ["Media"] and "Media" not in components:
        components.append("Media")
        steps.append("Supplement parser output with acquired media attachments")

    strategy_name = " + ".join(components) if components else "No Strategy"
    best = _select_best_source(acquired_ranked, all_ranked)

    return {
        "app_key": app_key,
        "display_name": display_name or app_key.title(),
        "strategy": strategy_name,
        "steps": steps,
        "reason": "; ".join(reason_parts),
        "recoverability": recoverability,
        "recoverability_score": score,
        "best_source": best.to_dict() if best else None,
        "recommended_parser_source": best.source_type if best and best.parser_ready else None,
        "live_database_unavailable": live_db_unavailable,
    }


def _select_best_source(
    acquired_ranked: List[ClassifiedSource],
    all_ranked: List[ClassifiedSource],
) -> Optional[ClassifiedSource]:
    """Pick best parser candidate from acquired sources; never fabricate."""
    for source in acquired_ranked:
        if source.parser_ready:
            return source
    for source in acquired_ranked:
        if source.acquired:
            return source
    return all_ranked[0] if all_ranked else None
