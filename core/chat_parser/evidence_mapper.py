"""Map acquired evidence rows to recovery messages."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


class EvidenceMapper:
    """Index evidence files for attachment and message linking."""

    def __init__(self, evidence_index: List[Dict[str, Any]], device_root: Path) -> None:
        self.device_root = Path(device_root)
        self.by_filename: Dict[str, Dict[str, Any]] = {}
        self.by_hash: Dict[str, Dict[str, Any]] = {}
        self.by_path: Dict[str, Dict[str, Any]] = {}
        for entry in evidence_index:
            rel = (entry.get("path") or "").replace("\\", "/")
            name = Path(rel).name.lower()
            if name:
                self.by_filename.setdefault(name, entry)
            sha = entry.get("sha256") or entry.get("hash")
            if sha:
                self.by_hash[sha.lower()] = entry
            if rel:
                self.by_path[rel.lower()] = entry

    def resolve(self, filename: Optional[str] = None, sha256: Optional[str] = None) -> Optional[Dict[str, Any]]:
        if sha256 and sha256.lower() in self.by_hash:
            return self.by_hash[sha256.lower()]
        if filename:
            return self.by_filename.get(Path(filename).name.lower())
        return None

    def link_fields(
        self,
        filename: Optional[str] = None,
        sha256: Optional[str] = None,
    ) -> Tuple[Optional[int], Optional[str], Optional[str], Optional[str]]:
        """Return evidence_id, sha256, source_file, acquisition_method."""
        entry = self.resolve(filename=filename, sha256=sha256)
        if not entry:
            return None, None, None, None
        return (
            entry.get("evidence_id"),
            entry.get("sha256") or entry.get("hash"),
            entry.get("path") or entry.get("source_path"),
            entry.get("collector") or "adb_acquisition",
        )

    def coverage_summary(self) -> Dict[str, Any]:
        return {
            "indexed_files": len(self.by_path),
            "unique_filenames": len(self.by_filename),
            "hashed_files": len(self.by_hash),
        }
