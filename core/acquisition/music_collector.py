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
        return [f"{root.rstrip('/')}/{self.RELATIVE_PATH}" for root in self._accessible_storage_roots()]

    def collect(self) -> Dict[str, Any]:
        target_dir = self._ensure_dir(self.ctx.evidence_root / "audio")
        try:
            for remote_path in self.get_remote_roots():
                self.ctx.diagnostic("INFO", f"Music: pull START -> {remote_path}")
                volume_tag = remote_path.strip("/").replace("/", "_")[:48] or "music"
                pulled = self._pull_remote_path(
                    remote_path,
                    target_dir / volume_tag,
                    stage_label="Music",
                    source_hint=remote_path,
                )
                self.ctx.diagnostic("INFO", f"Music: pull END -> {remote_path} success={pulled}")
                if not pulled:
                    raise RuntimeError(f"Music extraction failed for {remote_path}")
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
