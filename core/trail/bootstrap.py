"""Factory helper for :class:`~core.trail.engine.AndroidForensicTrailEngine`."""

from __future__ import annotations

from typing import Optional

from core.trail.engine import AndroidForensicTrailEngine


def create_trail_engine(db_path: Optional[str] = None) -> AndroidForensicTrailEngine:
    return AndroidForensicTrailEngine(db_path)
