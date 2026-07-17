"""Parameterized browser artifact collector."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Protocol

from core.acquisition.base import BaseCollector
from core.browser.chromium_config import BrowserArtifactTarget, BrowserPackageConfig, chromium_artifact_targets
from core.browser.firefox_config import FirefoxPackageConfig, firefox_artifact_targets


class _ArtifactConfig(Protocol):
    package_name: str
    app_key: str
    display_name: str


class BrowserCollector(BaseCollector):
    """Acquire browser artifacts for one configured browser package."""

    def __init__(self, context, browser_config: _ArtifactConfig, artifact_targets_fn: Callable) -> None:
        super().__init__(context)
        self.browser_config = browser_config
        self._artifact_targets_fn = artifact_targets_fn
        self.name = f"{browser_config.app_key}_browser"
        self.label = browser_config.display_name

    def get_remote_roots(self) -> List[str]:
        roots: List[str] = []
        for target in self._artifact_targets_fn(self.ctx.storage_root, self.browser_config):
            roots.extend(target.remote_paths)
        return roots

    def collect(self) -> Dict[str, Any]:
        discovery: Dict[str, Any] = {"packages": {}, "artifacts": {}, "warnings": []}
        any_success = False
        inaccessible: List[str] = []
        package = self.browser_config
        package_result: Dict[str, Any] = {"package_name": package.package_name, "artifacts": {}}
        for target in self._artifact_targets_fn(self.ctx.storage_root, package):
            artifact_result = self._collect_artifact_target(target, package.package_name)
            package_result["artifacts"][target.key] = artifact_result
            discovery["artifacts"][target.key] = artifact_result
            if artifact_result.get("status") == "success":
                any_success = True
            elif artifact_result.get("status") == "inaccessible":
                inaccessible.append(target.key)
                discovery["warnings"].append(f"{target.label} unavailable at {', '.join(target.remote_paths)}")
        discovery["packages"][package.package_name] = package_result
        summary_path = self._write_discovery_summary(discovery)
        status = "success" if any_success else "partial"
        self.ctx.write_log(self.name, status)
        self.ctx.log("SUCCESS" if any_success else "WARNING", f"{package.display_name} browser acquisition completed")
        return {
            "status": status,
            "path": str(self.ctx.evidence_root),
            "discovery_summary": str(summary_path),
            "artifacts_discovered": len(discovery["artifacts"]),
            "artifacts_inaccessible": inaccessible,
            "warnings": discovery["warnings"],
        }

    def _collect_artifact_target(self, target: BrowserArtifactTarget, package_name: str) -> Dict[str, Any]:
        pulled_any = False
        errors: List[str] = []
        for remote_path in target.remote_paths:
            local_staging = self._ensure_dir(
                self.ctx.evidence_root / target.evidence_subfolder / package_name / target.key.replace(".", "_")
            )
            try:
                discovered = self._discover_remote_files(remote_path)
                if discovered:
                    self.ctx.diagnostic("INFO", f"{self.label}: attempting pull -> {remote_path}")
                    before_count = len(self.ctx.evidence_index)
                    if self._pull_remote_path(
                        remote_path,
                        local_staging,
                        stage_label=target.label,
                        source_hint=f"{package_name}:{remote_path}",
                    ) and len(self.ctx.evidence_index) > before_count:
                        pulled_any = True
                        continue
                if self._pull_via_run_as(remote_path, package_name, local_staging, target.label):
                    pulled_any = True
            except Exception as exc:
                errors.append(f"{remote_path}: {exc}")
                self.ctx.diagnostic("WARNING", f"{self.label} artifact unavailable: {remote_path} :: {exc}")
        if pulled_any:
            return {"status": "success", "evidence_subfolder": target.evidence_subfolder, "errors": errors}
        return {"status": "inaccessible", "evidence_subfolder": target.evidence_subfolder, "errors": errors}

    def _pull_via_run_as(self, remote_path: str, package_name: str, local_staging: Path, label: str) -> bool:
        prefix = f"/data/data/{package_name}/"
        if not remote_path.startswith(prefix):
            return False
        relative_path = remote_path[len(prefix) :]
        if not relative_path:
            return False
        try:
            from core.adb_manager import adb_manager
            from core.recovery.sandbox_recovery import pull_sandbox_file

            adb_path = adb_manager.adb_path
            if not adb_path:
                return False
            safe_name = Path(relative_path).name
            if not safe_name:
                return False
            destination = local_staging / safe_name
            self.ctx.diagnostic("INFO", f"{self.label}: run-as fallback -> {relative_path}")
            if not pull_sandbox_file(
                adb_path=adb_path,
                package_name=package_name,
                relative_path=relative_path,
                destination=destination,
            ):
                return False
            self._append_evidence_index_entry(
                destination,
                label,
                "browser",
                destination.name,
                source_path=remote_path,
            )
            return True
        except Exception as exc:
            self.ctx.diagnostic("WARNING", f"{self.label} run-as fallback failed for {remote_path}: {exc}")
            return False

    def _write_discovery_summary(self, discovery: Dict[str, Any]) -> Path:
        summary_path = self.ctx.evidence_root / f"{self.browser_config.app_key}_acquisition.json"
        summary_path.write_text(
            json.dumps(
                {
                    "collector": self.name,
                    "browser": self.browser_config.app_key,
                    "case_number": self.ctx.case_number,
                    "device_uid": self.ctx.device_id,
                    "storage_root": self.ctx.storage_root,
                    **discovery,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return summary_path


def make_chromium_collector(context, config: BrowserPackageConfig) -> BrowserCollector:
    return BrowserCollector(context, config, chromium_artifact_targets)


def make_firefox_collector(context, config: FirefoxPackageConfig) -> BrowserCollector:
    return BrowserCollector(context, config, firefox_artifact_targets)
