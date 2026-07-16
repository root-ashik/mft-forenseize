"""Signal artifact collector.

Locates accessible Signal artifacts on a lawfully connected device,
pulls them on a best-effort basis, registers evidence, and returns
acquisition metadata. Parsing is handled separately by
:class:`~core.messaging.parsers.signal_parser.SignalParser`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from core.acquisition.base import BaseCollector
from core.messaging.signal_config import SignalArtifactTarget, artifact_targets, iter_active_packages


class SignalCollector(BaseCollector):
    """Discover and acquire Signal artifacts without parsing databases."""

    name = "signal_media"
    label = "Signal"

    def get_remote_roots(self) -> List[str]:
        roots: List[str] = []
        for package in self._iter_installed_packages(iter_active_packages()):
            for target in artifact_targets(
                self.ctx.storage_root,
                package,
                android_profile=self.ctx.android_profile,
                storage_layout=self.ctx.storage_layout,
            ):
                roots.extend(target.remote_paths)
        return roots

    def collect(self) -> Dict[str, Any]:
        discovery: Dict[str, Any] = {"packages": {}, "artifacts": {}, "warnings": []}
        any_success = False
        inaccessible: List[str] = []

        for package in self._iter_installed_packages(iter_active_packages()):
            package_result: Dict[str, Any] = {"package_name": package.package_name, "artifacts": {}}
            for target in artifact_targets(
                self.ctx.storage_root,
                package,
                android_profile=self.ctx.android_profile,
                storage_layout=self.ctx.storage_layout,
            ):
                artifact_result = self._collect_artifact_target(target, package.package_name)
                package_result["artifacts"][target.key] = artifact_result
                discovery["artifacts"][target.key] = artifact_result
                if artifact_result.get("status") == "success":
                    any_success = True
                elif artifact_result.get("status") == "inaccessible":
                    inaccessible.append(target.key)
                    discovery["warnings"].append(
                        f"{target.label} unavailable at {', '.join(target.remote_paths)}"
                    )
            discovery["packages"][package.package_name] = package_result

        summary_path = self._write_discovery_summary(discovery)
        status = "success" if any_success else "partial"
        self.ctx.write_log("extract_signal_media", status)
        if any_success:
            self.ctx.log("SUCCESS", "Signal artifact acquisition completed")
        else:
            self.ctx.log("WARNING", "Signal artifact acquisition completed with no accessible artifacts")

        return {
            "status": status,
            "path": str(self.ctx.evidence_root),
            "discovery_summary": str(summary_path),
            "artifacts_discovered": len(discovery["artifacts"]),
            "artifacts_inaccessible": inaccessible,
            "warnings": discovery["warnings"],
        }

    def _collect_artifact_target(self, target: SignalArtifactTarget, package_name: str) -> Dict[str, Any]:
        pulled_any = False
        errors: List[str] = []

        for remote_path in target.remote_paths:
            local_staging = self._ensure_dir(
                self.ctx.evidence_root / target.evidence_subfolder / package_name / target.key.replace(".", "_")
            )
            try:
                discovered_files = self._discover_remote_files(remote_path)
                if not discovered_files:
                    continue
                self.ctx.diagnostic("INFO", f"Signal: attempting pull -> {remote_path}")
                before_count = len(self.ctx.evidence_index)
                result = self._pull_remote_path(
                    remote_path,
                    local_staging,
                    stage_label=target.label,
                    source_hint=f"{package_name}:{remote_path}",
                )
                if result and len(self.ctx.evidence_index) > before_count:
                    pulled_any = True
            except Exception as exc:
                errors.append(f"{remote_path}: {exc}")
                self.ctx.diagnostic("WARNING", f"Signal artifact unavailable: {remote_path} :: {exc}")

        if pulled_any:
            return {"status": "success", "evidence_subfolder": target.evidence_subfolder, "errors": errors}
        if errors:
            return {"status": "inaccessible", "evidence_subfolder": target.evidence_subfolder, "errors": errors}
        return {"status": "inaccessible", "evidence_subfolder": target.evidence_subfolder}

    def _write_discovery_summary(self, discovery: Dict[str, Any]) -> Path:
        summary_path = self.ctx.evidence_root / "signal_acquisition.json"
        payload = {
            "collector": self.name,
            "case_number": self.ctx.case_number,
            "device_uid": self.ctx.device_id,
            "storage_root": self.ctx.storage_root,
            **discovery,
        }
        summary_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return summary_path
