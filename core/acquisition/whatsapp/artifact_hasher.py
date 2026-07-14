"""WhatsApp artifact hashing (Phase 5.2)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from core.hashing.engine import hash_file_dual


@dataclass(frozen=True)
class HashResult:
    sha256: str
    md5: str
    size: int
    success: bool
    error: Optional[str] = None

    def to_dict(self):
        return {
            "sha256": self.sha256,
            "md5": self.md5,
            "size": self.size,
            "success": self.success,
            "error": self.error,
        }


def hash_artifact(path: Path) -> HashResult:
    """Compute SHA-256 and MD5 for one acquired artifact."""
    try:
        sha256, md5, size = hash_file_dual(path)
        return HashResult(sha256=sha256, md5=md5, size=size, success=True)
    except Exception as exc:
        return HashResult(sha256="", md5="", size=0, success=False, error=str(exc))
