"""Best-effort recovery of deleted or orphaned files from accessible locations."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Set

from core.acquisition.base import BaseCollector
from core.recovery.connector_hints import discover_connector_deleted_paths
from core.recovery.manifest import RecoveryManifest, write_recovery_manifest
from core.recovery.recovery_engine import build_manifest_summary, classify_recovery_kind, make_recovered_record
from core.recovery.recovery_paths import (
    ORPHAN_EXTENSIONS,
    RecoveryLocation,
    iter_orphan_scan_roots,
    iter_recovery_targets,
)
from core.recovery.sandbox_recovery import recover_sandbox_fragments


class DeletedRecoveryCollector(BaseCollector):
    """Pull trash, lost-and-found, caches, and orphan files when accessible via ADB."""

    name = "deleted_file_recovery"
    label = "Deleted File Recovery"

    def collect(self) -> Dict[str, Any]:
        target_root = self._ensure_dir(self.ctx.evidence_root / "recovered_deleted")
        manifest = RecoveryManifest()
        scanned_locations: List[str] = []
        errors: List[str] = []

        storage_roots = self._accessible_storage_roots()
        self.ctx.diagnostic("INFO", f"Deleted recovery: storage roots={storage_roots}")

        for remote_path, location in iter_recovery_targets(storage_roots):
            scanned_locations.append(remote_path)
            self.ctx.diagnostic("INFO", f"Deleted recovery: probe {remote_path}")
            safe_name = remote_path.strip("/").replace("/", "__") or "root"
            local_path = target_root / safe_name
            try:
                pulled = self._pull_recovery_location(remote_path, local_path, location, manifest)
                if pulled:
                    manifest.locations_scanned.append(remote_path)
            except Exception as exc:
                errors.append(f"{remote_path}: {exc}")
                self.ctx.diagnostic("INFO", f"Deleted recovery skip {remote_path}: {exc}")

        orphan_count = self._scan_orphan_files(storage_roots, target_root, manifest)
        self.ctx.diagnostic("INFO", f"Deleted recovery: orphan candidates pulled={orphan_count}")

        sandbox_count = self._recover_sandbox_fragments(target_root, manifest)
        self.ctx.diagnostic("INFO", f"Deleted recovery: sandbox fragments pulled={sandbox_count}")

        connector_count = self._recover_connector_hints(target_root, manifest)
        self.ctx.diagnostic("INFO", f"Deleted recovery: connector hints pulled={connector_count}")

        manifest_path = target_root / "recovery_manifest.json"
        write_recovery_manifest(manifest_path, manifest)
        self._append_evidence_index_entry(
            manifest_path,
            "Recovered",
            "recovered_deleted",
            "recovery_manifest.json",
            source_path="deleted_file_recovery",
            recovered=True,
            deleted=True,
            recovery_source="recovery_manifest",
        )

        summary = build_manifest_summary(manifest)
        status = "success" if manifest.total_files > 0 else "partial"
        self.ctx.write_log("extract_deleted_recovery", status)
        self.ctx.log(
            "SUCCESS" if manifest.total_files else "INFO",
            f"Deleted file recovery: {manifest.total_files} file(s) from {len(manifest.locations_scanned)} location(s)",
        )
        return {
            "status": status,
            "path": str(target_root),
            "summary": summary,
            "recovered_paths": manifest.locations_scanned,
            "errors": errors,
            "logs": [self.ctx.log("INFO", "Deleted file recovery scan")],
        }

    def _pull_recovery_location(
        self,
        remote_path: str,
        local_path: Path,
        location: RecoveryLocation,
        manifest: RecoveryManifest,
    ) -> bool:
        before_count = len(self.ctx.evidence_index)
        pulled = self._pull_remote_path(
            remote_path,
            local_path,
            stage_label=location.label,
            source_hint=remote_path,
            recovered=True,
            deleted=True,
            recovery_source=location.source_key,
            preserve_category="Recovered",
        )
        self._record_manifest_entries(manifest, location, before_count)
        return pulled

    def _record_manifest_entries(
        self,
        manifest: RecoveryManifest,
        location: RecoveryLocation,
        index_start: int,
    ) -> None:
        for entry in self.ctx.evidence_index[index_start:]:
            if entry.get("collector") != self.name:
                continue
            relative_path = entry.get("path")
            if not relative_path:
                continue
            local_path = self.ctx.device_root / relative_path
            manifest.add_file(
                make_recovered_record(
                    remote_path=entry.get("source_path") or "",
                    local_path=local_path,
                    location=location,
                    sha256=entry.get("sha256"),
                )
            )

    def _scan_orphan_files(
        self,
        storage_roots: List[str],
        target_root: Path,
        manifest: RecoveryManifest,
    ) -> int:
        pulled = 0
        seen_remote: Set[str] = set()
        orphan_location = RecoveryLocation("", "orphan_scan", "Orphan / Partial Files")

        for scan_root in iter_orphan_scan_roots(storage_roots):
            self.ctx.diagnostic("INFO", f"Deleted recovery: orphan scan {scan_root}")
            try:
                files = self._discover_remote_files(scan_root)
            except Exception as exc:
                self.ctx.diagnostic("INFO", f"Orphan scan skip {scan_root}: {exc}")
                continue

            candidates = [
                remote_file
                for remote_file in files
                if self._is_orphan_file(remote_file) and remote_file not in seen_remote
            ]
            if not candidates:
                continue

            for index, remote_file in enumerate(candidates, start=1):
                seen_remote.add(remote_file)
                safe_name = remote_file.strip("/").replace("/", "__")
                local_file = target_root / "orphans" / safe_name
                local_file.parent.mkdir(parents=True, exist_ok=True)
                try:
                    self.ctx.run_adb(["pull", remote_file, str(local_file)], timeout=self.ctx.pull_timeout)
                except Exception as exc:
                    self.ctx.diagnostic("INFO", f"Orphan pull skip {remote_file}: {exc}")
                    continue
                if not local_file.exists():
                    continue

                recovered_dir = self._ensure_dir(self.ctx.evidence_root / "recovered_orphans")
                target_path = recovered_dir / local_file.name
                if target_path.exists():
                    target_path.unlink()
                target_path.write_bytes(local_file.read_bytes())
                self._append_evidence_index_entry(
                    target_path,
                    "Recovered",
                    "recovered_orphans",
                    remote_file,
                    source_path=remote_file,
                    recovered=True,
                    deleted=True,
                    recovery_source="orphan_scan",
                )
                manifest.add_file(
                    make_recovered_record(
                        remote_path=remote_file,
                        local_path=target_path,
                        location=orphan_location,
                        sha256=None,
                    )
                )
                pulled += 1
                if index % 50 == 0:
                    self.ctx.diagnostic("INFO", f"Deleted recovery: orphan progress {index}/{len(candidates)}")
        return pulled

    def _recover_sandbox_fragments(self, target_root: Path, manifest: RecoveryManifest) -> int:
        rows = recover_sandbox_fragments(
            run_adb=self.ctx.run_adb,
            evidence_root=self.ctx.evidence_root,
            diagnostic=self.ctx.diagnostic,
        )
        sandbox_location = RecoveryLocation("", "sandbox_run_as", "App Sandbox (run-as)")
        count = 0
        for row in rows:
            local_path = Path(row["local_path"])
            if not local_path.exists():
                continue
            target_path = self._ensure_dir(self.ctx.evidence_root / "recovered_sandbox") / local_path.name
            if target_path.exists():
                target_path.unlink()
            target_path.write_bytes(local_path.read_bytes())
            self._append_evidence_index_entry(
                target_path,
                "Recovered",
                "recovered_sandbox",
                row["relative_path"],
                source_path=f"{row['package_name']}:{row['relative_path']}",
                recovered=True,
                deleted=True,
                recovery_source="sandbox_run_as",
            )
            manifest.add_file(
                make_recovered_record(
                    remote_path=f"{row['package_name']}:{row['relative_path']}",
                    local_path=target_path,
                    location=sandbox_location,
                )
            )
            count += 1
        return count

    def _recover_connector_hints(self, target_root: Path, manifest: RecoveryManifest) -> int:
        hints = discover_connector_deleted_paths(self.ctx.evidence_root)
        if not hints:
            return 0

        connector_location = RecoveryLocation("", "connector_mediastore", "Connector MediaStore")
        count = 0
        for hint in hints:
            remote_path = hint["remote_path"]
            if remote_path.startswith("content://"):
                continue
            safe_name = remote_path.strip("/").replace("/", "__")
            local_file = target_root / "connector_hints" / safe_name
            try:
                if self._pull_remote_path(
                    remote_path,
                    local_file,
                    stage_label=hint["label"],
                    source_hint=remote_path,
                    recovered=True,
                    deleted=True,
                    recovery_source="connector_mediastore",
                    preserve_category="Recovered",
                ):
                    count += 1
                    manifest.locations_scanned.append(remote_path)
                    manifest.add_file(
                        make_recovered_record(
                            remote_path=remote_path,
                            local_path=local_file,
                            location=connector_location,
                        )
                    )
            except Exception as exc:
                self.ctx.diagnostic("INFO", f"Connector hint pull skip {remote_path}: {exc}")
        return count

    @staticmethod
    def _is_orphan_file(remote_path: str) -> bool:
        suffix = Path(remote_path).suffix.lower().lstrip(".")
        if suffix in ORPHAN_EXTENSIONS:
            return True
        lowered = remote_path.lower()
        return any(
            token in lowered
            for token in (
                ".trash",
                "lost.dir",
                "thumbnails",
                "/cache/",
                ".tmp",
                ".partial",
                ".bak",
                ".old",
            )
        )
