"""Collects camera/gallery media (DCIM, Pictures, Movies)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from core.acquisition.base import BaseCollector


class MediaCollector(BaseCollector):
    """Pulls the standard Android camera/gallery media folders."""

    name = "media_files"
    label = "Media"

    #: Relative to the discovered storage root (Android folder-name
    #: conventions, not a host-specific path).
    RELATIVE_PATHS = ("DCIM", "Pictures", "Movies")

    def get_remote_roots(self) -> List[str]:
        return [f"{self.ctx.storage_root}/{relative}" for relative in self.RELATIVE_PATHS]

    def collect(self) -> Dict[str, Any]:
        target_dir = self.ctx.evidence_root
        try:
            for remote_path in self.get_remote_roots():
                self.ctx.diagnostic("INFO", f"Media: pull path START -> {remote_path}")
                pulled = self._pull_remote_path(
                    remote_path,
                    target_dir / Path(remote_path).name,
                    stage_label=Path(remote_path).name,
                    source_hint=remote_path,
                )
                self.ctx.diagnostic("INFO", f"Media: pull path END -> {remote_path} success={pulled}")
                if not pulled:
                    raise RuntimeError(f"Media extraction failed for {remote_path}")
            self.ctx.write_log("extract_media", "success")
            self.ctx.log("SUCCESS", f"Media files saved to {target_dir}")
            return {"status": "success", "path": str(target_dir), "logs": [self.ctx.log("INFO", "Extracting media files")]}
        except Exception as exc:
            self.ctx.log("ERROR", f"Media extraction failed: {exc}")
            return {
                "status": "error",
                "path": str(target_dir),
                "error": str(exc),
                "logs": [self.ctx.log("ERROR", f"Media extraction failed: {exc}")],
            }
