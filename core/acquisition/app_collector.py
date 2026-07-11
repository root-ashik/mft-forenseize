"""Collects the installed application package list."""

from __future__ import annotations

from typing import Any, Dict

from core.acquisition.base import BaseCollector


class AppCollector(BaseCollector):
    """Pulls the installed package list via ``pm list packages``."""

    name = "installed_apps"
    label = "Apps"

    def collect(self) -> Dict[str, Any]:
        output_path = self._ensure_dir(self.ctx.evidence_root / "applications") / "packages.txt"
        try:
            self.ctx.diagnostic("INFO", "Apps: package list START")
            packages = self.ctx.run_adb(["shell", "pm", "list", "packages", "-f"])
            self.ctx.diagnostic("INFO", f"Apps: package list END output_length={len(packages)}")
            self._write_text(output_path, packages or "", "Applications", "applications", "adb shell pm list packages -f")
            self.ctx.write_log("extract_installed_apps", "success")
            self.ctx.log("SUCCESS", f"Installed apps saved to {output_path}")
            return {
                "status": "success",
                "path": str(output_path),
                "logs": [self.ctx.log("INFO", "Extracting installed apps")],
            }
        except Exception as exc:
            self.ctx.log("ERROR", f"Installed apps extraction failed: {exc}")
            return {
                "status": "error",
                "path": str(output_path),
                "error": str(exc),
                "logs": [self.ctx.log("ERROR", f"Installed apps extraction failed: {exc}")],
            }
