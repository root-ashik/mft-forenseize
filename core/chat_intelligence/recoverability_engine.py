"""Compute chat recoverability ratings from discovered and acquired sources."""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from core.chat_intelligence.artifact_classifier import (
    SOURCE_BACKUP,
    SOURCE_ENCRYPTED_BACKUP,
    SOURCE_EXPORT,
    SOURCE_MEDIA,
    SOURCE_METADATA,
    SOURCE_SQLITE,
    SOURCE_WAL,
    SQLITE_WAL_BUNDLE_QUALITY,
    ClassifiedSource,
    bundle_sqlite_quality,
)

RECOVERABILITY_EXCELLENT = "Excellent"
RECOVERABILITY_VERY_GOOD = "Very Good"
RECOVERABILITY_GOOD = "Good"
RECOVERABILITY_LIMITED = "Limited"
RECOVERABILITY_MINIMAL = "Minimal"
RECOVERABILITY_UNAVAILABLE = "Unavailable"


def _acquired_types(sources: List[ClassifiedSource]) -> set[str]:
    return {s.source_type for s in sources if s.acquired}


def compute_recoverability_score(sources: List[ClassifiedSource]) -> Tuple[float, str]:
    """Return numeric score (0–100) and human label based on **acquired** evidence only."""
    acquired = [s for s in sources if s.acquired]
    if not acquired:
        return 0.0, RECOVERABILITY_UNAVAILABLE

    types = _acquired_types(sources)
    has_sqlite = SOURCE_SQLITE in types
    has_wal = SOURCE_WAL in types
    has_export = SOURCE_EXPORT in types
    has_backup = any(t for t in types if t in {SOURCE_ENCRYPTED_BACKUP, SOURCE_BACKUP})
    has_media = SOURCE_MEDIA in types
    has_metadata_only = types.issubset({SOURCE_METADATA, "preferences", "logs", "cache", "temporary"})

    if has_sqlite and has_wal:
        score = SQLITE_WAL_BUNDLE_QUALITY
    elif has_sqlite:
        score = 90.0
    elif has_export:
        score = 75.0
    elif has_backup and has_media:
        score = 45.0  # encrypted backup + media — limited reconstruction
    elif has_backup:
        score = 25.0 if SOURCE_ENCRYPTED_BACKUP in types else 70.0
    elif has_media:
        score = 30.0
    elif has_metadata_only:
        score = 10.0
    else:
        score = max(s.quality_percent for s in acquired)

    label = score_to_label(score)
    return round(score, 1), label


def score_to_label(score: float) -> str:
    if score >= 95:
        return RECOVERABILITY_EXCELLENT
    if score >= 85:
        return RECOVERABILITY_VERY_GOOD
    if score >= 70:
        return RECOVERABILITY_GOOD
    if score >= 40:
        return RECOVERABILITY_LIMITED
    if score >= 10:
        return RECOVERABILITY_MINIMAL
    return RECOVERABILITY_UNAVAILABLE


def build_recoverability_report(sources: List[ClassifiedSource]) -> Dict[str, Any]:
    """Detailed recoverability block for chat_source_report.json."""
    score, label = compute_recoverability_score(sources)
    acquired = [s for s in sources if s.acquired]
    parser_ready = [s for s in acquired if s.parser_ready]

    reasons: List[str] = []
    if not acquired:
        reasons.append("No messaging artifacts were acquired for this application")
    else:
        if not parser_ready:
            reasons.append("No parser-ready database or export source was acquired")
        if any(s.source_type == SOURCE_ENCRYPTED_BACKUP for s in acquired):
            reasons.append("Encrypted backup present — decryption is not assumed")
        if SOURCE_MEDIA in _acquired_types(sources) and SOURCE_SQLITE not in _acquired_types(sources):
            reasons.append("Only media acquired — chat text reconstruction will be partial")

    return {
        "level": label,
        "score": score,
        "acquired_source_count": len(acquired),
        "parser_ready_count": len(parser_ready),
        "reasons": reasons,
    }
