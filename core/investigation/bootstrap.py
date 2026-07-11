"""Factory helper for a ready-to-use :class:`~core.investigation.engine.InvestigationEngine`.

Mirrors ``core/system/bootstrap.py``/``core/browser/bootstrap.py``/
``core/messaging/bootstrap.py`` for naming symmetry, even though
``InvestigationEngine`` has no parser to register -- it only orchestrates
the other frameworks' already-registered engines.
"""

from __future__ import annotations

from typing import Optional

from core.investigation.engine import InvestigationEngine


def create_investigation_engine(db_path: Optional[str] = None) -> InvestigationEngine:
    """Return a ready-to-use :class:`InvestigationEngine`."""
    return InvestigationEngine(db_path)
