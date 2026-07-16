"""Telegram artifact collector.

Locates accessible Telegram artifacts on a lawfully connected device,
pulls them on a best-effort basis, registers evidence, and returns
acquisition metadata. Parsing is handled separately by
:class:`~core.messaging.parsers.telegram_parser.TelegramParser`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from core.acquisition.base import BaseCollector
from core.messaging.telegram_config import (
    DATABASE_FILENAMES,
    DATABASE_SIDECAR_SUFFIXES,
    TelegramArtifactTarget,
    artifact_targets,
    iter_active_packages,
)


class TelegramCollector(BaseCollector):
    """Discover and acquire Telegram artifacts without parsing databases."""

    name = "telegram_media"
    label = "Telegram"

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

        for package in self._iter_installed_packages(iter_active_packages()):
            db_result = self._collect_priority_databases(package.package_name)
            discovery.setdefault("priority_databases", {})[package.package_name] = db_result
            if db_result.get("status") == "success":
                any_success = True

        summary_path = self._write_discovery_summary(discovery)
        status = "success" if any_success else "partial"
        self.ctx.write_log("extract_telegram_media", status)
        if any_success:
            self.ctx.log("SUCCESS", "Telegram artifact acquisition completed")
        else:
            self.ctx.log("WARNING", "Telegram artifact acquisition completed with no accessible artifacts")

        return {
            "status": status,
            "path": str(self.ctx.evidence_root),
            "discovery_summary": str(summary_path),
            "artifacts_discovered": len(discovery["artifacts"]),
            "artifacts_inaccessible": inaccessible,
            "warnings": discovery["warnings"],
        }

    def _collect_artifact_target(self, target: TelegramArtifactTarget, package_name: str) -> Dict[str, Any]:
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
                self.ctx.diagnostic("INFO", f"Telegram: attempting pull -> {remote_path}")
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
                self.ctx.diagnostic("WARNING", f"Telegram artifact unavailable: {remote_path} :: {exc}")

        if pulled_any:
            return {"status": "success", "evidence_subfolder": target.evidence_subfolder, "errors": errors}
        if errors:
            return {"status": "inaccessible", "evidence_subfolder": target.evidence_subfolder, "errors": errors}
        return {"status": "inaccessible", "evidence_subfolder": target.evidence_subfolder}

    def _collect_priority_databases(self, package_name: str) -> Dict[str, Any]:
        """Pull ``cache4.db`` and WAL/SHM sidecars from discovered account folders."""
        pulled: List[str] = []
        errors: List[str] = []
        search_roots = [
            f"/data/data/{package_name}/files",
            f"/data/data/{package_name}/databases",
            f"{self.ctx.storage_root.rstrip('/')}/Android/media/{package_name}/Telegram/Databases",
            f"{self.ctx.storage_root.rstrip('/')}/Telegram/Databases",
        ]

        for root in search_roots:
            try:
                discovered = self._discover_remote_files(root)
            except Exception as exc:
                errors.append(f"{root}: {exc}")
                continue
            for remote_file in discovered:
                remote_name = Path(remote_file).name
                if remote_name not in DATABASE_FILENAMES and not any(
                    remote_name.endswith(f"{base}{suffix}")
                    for base in DATABASE_FILENAMES
                    for suffix in DATABASE_SIDECAR_SUFFIXES
                ):
                    continue
                local_dir = self._ensure_dir(
                    self.ctx.evidence_root
                    / "telegram_databases"
                    / package_name
                    / Path(remote_file).parent.name
                )
                local_file = local_dir / remote_name
                try:
                    before_count = len(self.ctx.evidence_index)
                    self.ctx.run_adb(["pull", remote_file, str(local_file)], timeout=self.ctx.pull_timeout)
                    if local_file.exists():
                        self._append_evidence_index_entry(
                            local_file,
                            "Telegram Databases",
                            "telegram_databases",
                            f"{package_name}:{remote_file}",
                            source_path=remote_file,
                        )
                        if len(self.ctx.evidence_index) > before_count:
                            pulled.append(remote_file)
                except Exception as exc:
                    errors.append(f"{remote_file}: {exc}")

        if pulled:
            return {"status": "success", "files": pulled, "errors": errors}
        return {"status": "inaccessible", "errors": errors}

    def _write_discovery_summary(self, discovery: Dict[str, Any]) -> Path:
        summary_path = self.ctx.evidence_root / "telegram_acquisition.json"
        payload = {
            "collector": self.name,
            "case_number": self.ctx.case_number,
            "device_uid": self.ctx.device_id,
            "storage_root": self.ctx.storage_root,
            **discovery,
        }
        summary_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return summary_path
