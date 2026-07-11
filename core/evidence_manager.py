"""Backward-compatible import path for :mod:`core.evidence.manager`.

Evidence persistence logic now lives in ``core/evidence/manager.py`` as
part of the Phase 1 architecture cleanup. This module is kept so existing
imports (``from core.evidence_manager import EvidenceManager``) continue
to work unchanged across the UI layer and test suite.
"""

from core.evidence.manager import (
    EvidenceManager,
    evidence_manager,
    get_evidence_by_case,
    get_evidence_by_device,
    get_evidence_count,
    register_directory,
    register_file,
)

__all__ = [
    "EvidenceManager",
    "evidence_manager",
    "get_evidence_by_case",
    "get_evidence_by_device",
    "get_evidence_count",
    "register_directory",
    "register_file",
]
