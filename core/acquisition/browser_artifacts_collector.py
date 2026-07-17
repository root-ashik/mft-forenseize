"""Orchestrates acquisition for all supported browsers."""

from __future__ import annotations

from typing import Any, Dict, Iterator, List

from core.acquisition.base import BaseCollector
from core.acquisition.browser_collector import make_chromium_collector, make_firefox_collector
from core.browser.chromium_config import BrowserPackageConfig, iter_active_chromium_packages
from core.browser.firefox_config import FirefoxPackageConfig, iter_active_firefox_packages


class BrowserArtifactsCollector(BaseCollector):
    name = "browser_artifacts"
    label = "Browser Artifacts"

    def get_remote_roots(self) -> List[str]:
        roots: List[str] = []
        for package in self._iter_installed_browser_packages(iter_active_chromium_packages()):
            collector = make_chromium_collector(self.ctx, package)
            roots.extend(collector.get_remote_roots())
        for package in self._iter_installed_browser_packages(iter_active_firefox_packages()):
            collector = make_firefox_collector(self.ctx, package)
            roots.extend(collector.get_remote_roots())
        return roots

    def _iter_installed_browser_packages(self, packages: Iterator[Any]) -> Iterator[Any]:
        yield from self._iter_installed_packages(packages)

    def collect(self) -> Dict[str, Any]:
        results: Dict[str, Any] = {}
        warnings: List[str] = []
        any_success = False
        installed_chromium = list(self._iter_installed_browser_packages(iter_active_chromium_packages()))
        installed_firefox = list(self._iter_installed_browser_packages(iter_active_firefox_packages()))
        if not installed_chromium and not installed_firefox:
            self.ctx.log("WARNING", "Browser Artifacts: no supported browsers installed on device")
            warnings.append("No supported browsers installed")
        for package in installed_chromium:
            collector = make_chromium_collector(self.ctx, package)
            result = collector.safe_collect()
            results[collector.name] = result
            warnings.extend(result.get("warnings", []))
            if result.get("status") in ("success", "partial"):
                any_success = any_success or result.get("status") == "success"
        for package in installed_firefox:
            collector = make_firefox_collector(self.ctx, package)
            result = collector.safe_collect()
            results[collector.name] = result
            warnings.extend(result.get("warnings", []))
            if result.get("status") in ("success", "partial"):
                any_success = any_success or result.get("status") == "success"
        status = "success" if any_success else "partial"
        self.ctx.write_log("browser_artifacts", status)
        self.ctx.log("SUCCESS" if any_success else "WARNING", "Browser artifact acquisition completed")
        return {
            "status": status,
            "path": str(self.ctx.evidence_root),
            "browser_results": results,
            "warnings": warnings,
            "installed_browsers": [
                {"app_key": package.app_key, "package_name": package.package_name, "display_name": package.display_name}
                for package in (*installed_chromium, *installed_firefox)
            ],
        }
