"""Recovery manifest helpers for deleted-file acquisition."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class RecoveredFileRecord:
    package_name: str = ""
    filename: str = ""
    remote_path: str = ""
    local_path: str = ""
    recovery_source: str = ""
    recovery_label: str = ""
    file_kind: str = "other"
    size: int = 0
    sha256: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class RecoveryManifest:
    generated_at: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    total_files: int = 0
    total_bytes: int = 0
    locations_scanned: List[str] = field(default_factory=list)
    by_source: Dict[str, int] = field(default_factory=dict)
    by_kind: Dict[str, int] = field(default_factory=dict)
    files: List[RecoveredFileRecord] = field(default_factory=list)

    def add_file(self, record: RecoveredFileRecord) -> None:
        self.files.append(record)
        self.total_files += 1
        self.total_bytes += record.size
        self.by_source[record.recovery_source] = self.by_source.get(record.recovery_source, 0) + 1
        self.by_kind[record.file_kind] = self.by_kind.get(record.file_kind, 0) + 1

    def to_dict(self) -> Dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "total_files": self.total_files,
            "total_bytes": self.total_bytes,
            "locations_scanned": self.locations_scanned,
            "by_source": self.by_source,
            "by_kind": self.by_kind,
            "files": [record.to_dict() for record in self.files],
        }


def write_recovery_manifest(path: Path, manifest: RecoveryManifest) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest.to_dict(), indent=2), encoding="utf-8")


def load_recovery_manifest(path: Path) -> Optional[RecoveryManifest]:
    if not path.exists():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    manifest = RecoveryManifest(
        generated_at=payload.get("generated_at", ""),
        total_files=payload.get("total_files", 0),
        total_bytes=payload.get("total_bytes", 0),
        locations_scanned=list(payload.get("locations_scanned", [])),
        by_source=dict(payload.get("by_source", {})),
        by_kind=dict(payload.get("by_kind", {})),
    )
    for row in payload.get("files", []):
        manifest.files.append(RecoveredFileRecord(**row))
    return manifest
