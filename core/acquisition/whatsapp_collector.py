"""WhatsApp artifact collector.

Locates accessible WhatsApp artifacts on a lawfully connected device,
pulls them on a best-effort basis, registers evidence, and returns
acquisition metadata. Parsing is handled separately by
:class:`~core.messaging.parsers.whatsapp_parser.WhatsAppParser`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from core.acquisition.base import BaseCollector
from core.acquisition.shell_utils import (
    FAILURE_MISSING,
    FAILURE_SANDBOX_RESTRICTED,
    classify_adb_failure,
    log_level_for_failure,
    normalize_failure_reason,
    run_shell_path_exists,
)
from core.messaging.whatsapp_config import WhatsAppArtifactTarget, artifact_targets, iter_active_packages


class WhatsAppCollector(BaseCollector):
    """Discover and acquire WhatsApp artifacts without parsing databases."""

    name = "whatsapp_media"
    label = "WhatsApp"

    def get_remote_roots(self) -> List[str]:
        roots: List[str] = []
        for package in iter_active_packages():
            for target in artifact_targets(self.ctx.storage_root, package):
                roots.extend(target.remote_paths)
        return roots

    def collect(self) -> Dict[str, Any]:
        discovery: Dict[str, Any] = {"packages": {}, "artifacts": {}, "warnings": []}
        any_success = False
        inaccessible: List[str] = []

        for package in iter_active_packages():
            package_result: Dict[str, Any] = {"package_name": package.package_name, "artifacts": {}}
            for target in artifact_targets(self.ctx.storage_root, package):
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
        self.ctx.write_log("extract_whatsapp_media", status)
        if any_success:
            self.ctx.log("SUCCESS", "WhatsApp artifact acquisition completed")
        else:
            self.ctx.log("WARNING", "WhatsApp artifact acquisition completed with no accessible artifacts")

        return {
            "status": status,
            "path": str(self.ctx.evidence_root),
            "discovery_summary": str(summary_path),
            "artifacts_discovered": len(discovery["artifacts"]),
            "artifacts_inaccessible": inaccessible,
            "warnings": discovery["warnings"],
        }

    def _collect_artifact_target(self, target: WhatsAppArtifactTarget, package_name: str) -> Dict[str, Any]:
        pulled_any = False
        path_results: List[Dict[str, Any]] = []
        errors: List[str] = []

        for remote_path in target.remote_paths:
            local_staging = self._ensure_dir(
                self.ctx.evidence_root / target.evidence_subfolder / package_name / target.key.replace(".", "_")
                / Path(remote_path).name.replace(" ", "_")
            )
            path_entry: Dict[str, Any] = {"path": remote_path, "status": "missing"}
            try:
                if not run_shell_path_exists(self.ctx.run_adb, remote_path, self.ctx.discovery_timeout):
                    self.ctx.diagnostic("INFO", f"Missing: {remote_path}")
                    path_entry["status"] = FAILURE_MISSING
                    path_results.append(path_entry)
                    continue

                discovered_files = self._discover_remote_files(remote_path)
                if not discovered_files:
                    path_entry["status"] = "empty"
                    path_results.append(path_entry)
                    continue

                self.ctx.diagnostic("INFO", f"WhatsApp: attempting pull -> {remote_path}")
                before_count = len(self.ctx.evidence_index)
                self._pull_remote_path(
                    remote_path,
                    local_staging,
                    stage_label=target.label,
                    source_hint=f"{package_name}:{remote_path}",
                )
                if len(self.ctx.evidence_index) > before_count:
                    pulled_any = True
                    path_entry["status"] = "success"
                else:
                    path_entry["status"] = "partial"
                path_results.append(path_entry)
            except Exception as exc:
                reason = normalize_failure_reason(classify_adb_failure(exc, remote_path), remote_path)
                errors.append(f"{remote_path}: {reason}")
                path_entry["status"] = reason
                path_results.append(path_entry)
                level = log_level_for_failure(reason)
                self.ctx.diagnostic(level, f"WhatsApp artifact unavailable: {remote_path} :: {reason}")

        if pulled_any:
            return {
                "status": "success",
                "evidence_subfolder": target.evidence_subfolder,
                "errors": errors,
                "paths": path_results,
            }
        if any(entry.get("status") == FAILURE_SANDBOX_RESTRICTED for entry in path_results):
            return {
                "status": "inaccessible",
                "evidence_subfolder": target.evidence_subfolder,
                "reason": FAILURE_SANDBOX_RESTRICTED,
                "errors": errors,
                "paths": path_results,
            }
        return {
            "status": "inaccessible",
            "evidence_subfolder": target.evidence_subfolder,
            "errors": errors,
            "paths": path_results,
        }

    def _write_discovery_summary(self, discovery: Dict[str, Any]) -> Path:
        summary_path = self.ctx.evidence_root / "whatsapp_acquisition.json"
        payload = {
            "collector": self.name,
            "case_number": self.ctx.case_number,
            "device_uid": self.ctx.device_id,
            "storage_root": self.ctx.storage_root,
            **discovery,
        }
        summary_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return summary_path
