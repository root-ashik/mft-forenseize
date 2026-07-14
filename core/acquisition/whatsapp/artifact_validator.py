"""WhatsApp artifact validation (Phase 5.2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class ValidationResult:
    artifact_id: str
    path: str
    valid: bool
    file_exists: bool = False
    readable: bool = False
    hash_generated: bool = False
    copied_successfully: bool = False
    evidence_registered: bool = False
    size_matches: bool = True
    errors: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "artifact_id": self.artifact_id,
            "path": self.path,
            "valid": self.valid,
            "file_exists": self.file_exists,
            "readable": self.readable,
            "hash_generated": self.hash_generated,
            "copied_successfully": self.copied_successfully,
            "evidence_registered": self.evidence_registered,
            "size_matches": self.size_matches,
            "errors": list(self.errors),
        }


def validate_acquired_artifact(
    *,
    artifact_id: str,
    local_path: Optional[Path],
    sha256: str,
    expected_size: int,
    evidence_registered: bool,
) -> ValidationResult:
    """Verify an acquired artifact meets forensic integrity requirements."""
    result = ValidationResult(artifact_id=artifact_id, path=str(local_path or ""), valid=False)

    if local_path is None or not local_path.exists():
        result.errors.append("local file missing after acquisition")
        return result

    result.file_exists = True
    try:
        size = local_path.stat().st_size
        result.readable = True
        result.copied_successfully = size > 0 or local_path.is_dir()
        if expected_size > 0 and size != expected_size and local_path.is_file():
            result.size_matches = False
            result.errors.append(f"size mismatch expected={expected_size} actual={size}")
    except OSError as exc:
        result.errors.append(f"not readable: {exc}")
        return result

    if not sha256:
        result.errors.append("hash not generated")
    else:
        result.hash_generated = True

    result.evidence_registered = evidence_registered
    if not evidence_registered:
        result.errors.append("evidence not registered")

    result.valid = (
        result.file_exists
        and result.readable
        and result.hash_generated
        and result.copied_successfully
        and result.evidence_registered
        and result.size_matches
    )
    return result
