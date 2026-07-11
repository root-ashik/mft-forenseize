"""Collects audio/music files from device storage."""

from __future__ import annotations

from typing import Any, Dict, List

from core.acquisition.base import BaseCollector


class MusicCollector(BaseCollector):
    """Pulls the device's ``Music`` folder."""

    name = "music"
    label = "Music"
    RELATIVE_PATH = "Music"

    def get_remote_roots(self) -> List[str]:
        return [f"{self.ctx.storage_root}/{self.RELATIVE_PATH}"]

    def collect(self) -> Dict[str, Any]:
        target_dir = self._ensure_dir(self.ctx.evidence_root / "audio")
        remote_path = self.get_remote_roots()[0]
        try:
            self.ctx.diagnostic("INFO", f"Music: pull START -> {remote_path}")
            pulled = self._pull_remote_path(remote_path, target_dir, stage_label="Music", source_hint=remote_path)
            self.ctx.diagnostic("INFO", f"Music: pull END -> {remote_path} success={pulled}")
            if not pulled:
                raise RuntimeError("Music extraction failed")
            self.ctx.write_log("extract_music", "success")
            self.ctx.log("SUCCESS", f"Music saved to {target_dir}")
            return {"status": "success", "path": str(target_dir), "logs": [self.ctx.log("INFO", "Extracting music")]}
        except Exception as exc:
            self.ctx.log("ERROR", f"Music extraction failed: {exc}")
            return {
                "status": "error",
                "path": str(target_dir),
                "error": str(exc),
                "logs": [self.ctx.log("ERROR", f"Music extraction failed: {exc}")],
            }
