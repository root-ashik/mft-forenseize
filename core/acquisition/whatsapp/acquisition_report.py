"""WhatsApp acquisition report writers (Phase 5.2)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from core.acquisition.whatsapp.artifact_queue import QueueItem
from core.acquisition.whatsapp.artifact_validator import ValidationResult


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def write_acquisition_reports(
    evidence_root: Path,
    *,
    queue: List[QueueItem],
    validations: List[ValidationResult],
    hashes: List[Dict[str, Any]],
    summary: Dict[str, Any],
) -> Dict[str, str]:
    """Persist Phase 5.2 output artifacts under the evidence root."""
    artifacts_path = evidence_root / "whatsapp_artifacts.json"
    hashes_path = evidence_root / "whatsapp_hashes.json"
    validation_path = evidence_root / "whatsapp_validation.json"
    summary_path = evidence_root / "whatsapp_acquisition_summary.json"

    _write_json(
        artifacts_path,
        {
            "artifacts": [item.to_dict() for item in queue],
            "count": len(queue),
        },
    )
    _write_json(
        hashes_path,
        {
            "hashes": hashes,
            "count": len(hashes),
        },
    )
    _write_json(
        validation_path,
        {
            "validations": [result.to_dict() for result in validations],
            "valid_count": sum(1 for result in validations if result.valid),
            "invalid_count": sum(1 for result in validations if not result.valid),
        },
    )
    _write_json(summary_path, summary)

    return {
        "whatsapp_artifacts": str(artifacts_path),
        "whatsapp_hashes": str(hashes_path),
        "whatsapp_validation": str(validation_path),
        "whatsapp_acquisition_summary": str(summary_path),
    }
