"""Collects the device Downloads folder."""

from __future__ import annotations

from typing import Any, Dict, List

from core.acquisition.base import BaseCollector


class DownloadsCollector(BaseCollector):
    """Pulls the device's ``Download`` folder."""

    name = "downloads"
    label = "Downloads"
    RELATIVE_PATH = "Download"

    def get_remote_roots(self) -> List[str]:
        return [f"{self.ctx.storage_root}/{self.RELATIVE_PATH}"]

    def collect(self) -> Dict[str, Any]:
        target_dir = self._ensure_dir(self.ctx.evidence_root / "downloads")
        remote_path = self.get_remote_roots()[0]
        try:
            self.ctx.diagnostic("INFO", f"Downloads: pull START -> {remote_path}")
            pulled = self._pull_remote_path(remote_path, target_dir, stage_label="Downloads", source_hint=remote_path)
            self.ctx.diagnostic("INFO", f"Downloads: pull END -> {remote_path} success={pulled}")
            if not pulled:
                raise RuntimeError("Downloads extraction failed")
            self.ctx.write_log("extract_downloads", "success")
            self.ctx.log("SUCCESS", f"Downloads saved to {target_dir}")
            return {"status": "success", "path": str(target_dir), "logs": [self.ctx.log("INFO", "Extracting downloads")]}
        except Exception as exc:
            self.ctx.log("ERROR", f"Downloads extraction failed: {exc}")
            return {
                "status": "error",
                "path": str(target_dir),
                "error": str(exc),
                "logs": [self.ctx.log("ERROR", f"Downloads extraction failed: {exc}")],
            }
