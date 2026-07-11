"""Rank messaging sources by forensic value."""

from __future__ import annotations

from typing import Dict, List

from core.chat_intelligence.artifact_classifier import (
    SOURCE_BACKUP,
    SOURCE_ENCRYPTED_BACKUP,
    SOURCE_EXPORT,
    SOURCE_LIVE_DATABASE,
    SOURCE_LOGS,
    SOURCE_MEDIA,
    SOURCE_METADATA,
    SOURCE_PREFERENCES,
    SOURCE_SHM,
    SOURCE_SQLITE,
    SOURCE_WAL,
    ClassifiedSource,
)

# Lower number = higher priority
PRIORITY_ORDER: Dict[str, int] = {
    SOURCE_SQLITE: 1,
    SOURCE_LIVE_DATABASE: 1,
    SOURCE_WAL: 2,
    SOURCE_SHM: 3,
    SOURCE_BACKUP: 4,
    SOURCE_EXPORT: 5,
    SOURCE_MEDIA: 6,
    SOURCE_METADATA: 7,
    SOURCE_PREFERENCES: 7,
    SOURCE_LOGS: 8,
    SOURCE_ENCRYPTED_BACKUP: 9,  # catalog only — below export/media for parsing
}


def priority_for(source_type: str) -> int:
    return PRIORITY_ORDER.get(source_type, 99)


def apply_priority(sources: List[ClassifiedSource]) -> List[ClassifiedSource]:
    """Assign priority rank to each source."""
    for source in sources:
        source.priority = priority_for(source.source_type)
    return sources


def rank_sources(sources: List[ClassifiedSource], *, acquired_only: bool = False) -> List[ClassifiedSource]:
    """Return sources sorted by priority then quality (descending)."""
    filtered = [s for s in sources if s.acquired] if acquired_only else list(sources)
    apply_priority(filtered)
    return sorted(
        filtered,
        key=lambda s: (s.priority, -s.quality_percent, s.label),
    )


def rank_source_types(source_types: List[str]) -> List[str]:
    """Rank unique source types present for an app."""
    unique = list(dict.fromkeys(source_types))
    return sorted(unique, key=lambda t: priority_for(t))
