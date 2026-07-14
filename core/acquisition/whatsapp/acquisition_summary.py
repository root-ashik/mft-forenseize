"""WhatsApp acquisition summary builder (Phase 5.2)."""

from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List

from core.acquisition.whatsapp.artifact_queue import (
    STATUS_ACQUIRED,
    STATUS_DUPLICATE,
    STATUS_HASH_FAILED,
    STATUS_MISSING,
    STATUS_PERMISSION_DENIED,
    STATUS_SANDBOX_RESTRICTED,
    QueueItem,
)


def build_acquisition_summary(
    queue: List[QueueItem],
    *,
    case_number: str,
    device_uid: str,
    storage_root: str,
) -> Dict[str, Any]:
    """Build investigator-facing acquisition summary statistics."""
    status_counts = Counter(item.status for item in queue)
    parser_ready_count = sum(1 for item in queue if item.parser_ready)
    recoverability_counts = Counter(item.recoverability for item in queue)

    return {
        "case_number": case_number,
        "device_uid": device_uid,
        "storage_root": storage_root,
        "artifacts_found": len(queue),
        "artifacts_acquired": status_counts.get(STATUS_ACQUIRED, 0),
        "artifacts_missing": status_counts.get(STATUS_MISSING, 0),
        "sandbox_restricted": status_counts.get(STATUS_SANDBOX_RESTRICTED, 0),
        "permission_denied": status_counts.get(STATUS_PERMISSION_DENIED, 0),
        "duplicates": status_counts.get(STATUS_DUPLICATE, 0),
        "hash_failures": status_counts.get(STATUS_HASH_FAILED, 0),
        "parser_ready_count": parser_ready_count,
        "recoverability": dict(recoverability_counts),
        "status_breakdown": dict(status_counts),
        "files_acquired_total": sum(item.files_acquired for item in queue),
        "bytes_acquired_total": sum(
            item.estimated_size for item in queue if item.status == STATUS_ACQUIRED and item.estimated_size
        ),
    }
