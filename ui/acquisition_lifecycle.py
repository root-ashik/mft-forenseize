"""Acquisition lifecycle logging (Phase 10.1.6)."""

from __future__ import annotations

from core.utils.logger import get_logger

logger = get_logger(__name__)

ACQUISITION_START = "ACQUISITION START"
ACQUISITION_COMPLETE = "ACQUISITION COMPLETE"
GENERATING_REPORTS = "GENERATING REPORTS"
REPORTS_COMPLETE = "REPORTS COMPLETE"
REFRESHING_EVIDENCE_DATABASE = "REFRESHING EVIDENCE DATABASE"
REFRESH_COMPLETE = "REFRESH COMPLETE"
OPENING_EVIDENCE_VIEWER = "OPENING EVIDENCE VIEWER"
EVIDENCE_VIEWER_READY = "EVIDENCE VIEWER READY"
LIFECYCLE_ERROR = "ERROR"


def log_lifecycle(stage: str, detail: str = "") -> None:
    """Emit a structured acquisition lifecycle log line."""
    if detail:
        logger.info("%s — %s", stage, detail)
    else:
        logger.info("%s", stage)


def log_lifecycle_error(stage: str, exc: BaseException) -> None:
    """Log a lifecycle failure with full traceback."""
    logger.exception("%s — %s: %s", LIFECYCLE_ERROR, stage, exc)
