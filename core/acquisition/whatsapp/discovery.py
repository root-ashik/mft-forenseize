"""WhatsApp artifact discovery for lawful ADB acquisition (Phase 5.1).

Probes candidate WhatsApp and WhatsApp Business locations exposed by the
current acquisition method. Reports accessible and inaccessible artifacts
without attempting unsupported access to protected application storage.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from core.acquisition.shell_utils import (
    FAILURE_MISSING,
    FAILURE_SANDBOX_RESTRICTED,
    classify_adb_failure,
    is_sandbox_path,
    quote_shell_path,
    run_shell_path_exists,
)
from core.messaging.whatsapp_config import (
    MEDIA_SUBFOLDERS,
    WHATSAPP_PACKAGES,
    WhatsAppPackageConfig,
    media_candidate_paths,
)

# Sidecar files probed alongside primary SQLite databases.
WAL_FILENAMES: Tuple[str, ...] = (
    "msgstore.db-wal",
    "wa.db-wal",
)

SHM_FILENAMES: Tuple[str, ...] = (
    "msgstore.db-shm",
    "wa.db-shm",
)

ENCRYPTED_BACKUP_FILENAMES: Tuple[str, ...] = (
    "msgstore.db.crypt12",
    "msgstore.db.crypt14",
    "msgstore.db.crypt15",
)

CONTACT_DATABASE_FILENAMES: Tuple[str, ...] = ("wa.db",)

LIVE_DATABASE_FILENAMES: Tuple[str, ...] = ("msgstore.db",)

MEDIA_DIRECTORY_LABELS: Tuple[str, ...] = MEDIA_SUBFOLDERS + (
    "WhatsApp Status",
    ".Statuses",
)

BACKUP_DIRECTORY_PATHS: Tuple[str, ...] = (
    "Backups",
    "Backups/com.whatsapp",
    "Databases",
)

EXPORT_DIRECTORY_PATHS: Tuple[str, ...] = (
    "Download/WhatsApp",
    "Documents/WhatsApp",
    "Download",
)


@dataclass(frozen=True)
class DiscoveredArtifact:
    """One probed WhatsApp artifact location."""

    artifact_name: str
    artifact_type: str
    path: str
    exists: bool = False
    size: int = 0
    modified_time: str = ""
    accessible: bool = False
    notes: str = ""
    package_name: str = ""
    app_key: str = ""

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload.pop("package_name", None)
        payload.pop("app_key", None)
        return payload


@dataclass
class PackageDiscoveryInfo:
    """Discovery summary for one WhatsApp package."""

    package_name: str
    display_name: str
    app_key: str
    installed: bool = False
    app_version: str = ""
    artifacts: List[DiscoveredArtifact] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "package_name": self.package_name,
            "display_name": self.display_name,
            "app_key": self.app_key,
            "installed": self.installed,
            "app_version": self.app_version,
            "artifacts": [artifact.to_dict() for artifact in self.artifacts],
        }


@dataclass
class WhatsAppDiscoveryReport:
    """Structured forensic discovery object for downstream modules."""

    android_version: str = ""
    device_manufacturer: str = ""
    device_model: str = ""
    storage_root: str = ""
    packages: Dict[str, PackageDiscoveryInfo] = field(default_factory=dict)
    artifacts: List[Dict[str, Any]] = field(default_factory=list)
    discovery_log: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "android_version": self.android_version,
            "device_manufacturer": self.device_manufacturer,
            "device_model": self.device_model,
            "storage_root": self.storage_root,
            "packages": {key: package.to_dict() for key, package in self.packages.items()},
            "artifacts": list(self.artifacts),
            "discovery_log": list(self.discovery_log),
            "summary": {
                "package_count": len(self.packages),
                "artifact_count": len(self.artifacts),
                "accessible_count": sum(1 for item in self.artifacts if item.get("accessible")),
                "existing_count": sum(1 for item in self.artifacts if item.get("exists")),
            },
        }


class WhatsAppDiscovery:
    """Discover WhatsApp and WhatsApp Business artifacts on a connected device."""

    def __init__(
        self,
        run_adb: Callable[..., str],
        storage_root: str,
        *,
        log: Optional[Callable[[str, str], str]] = None,
        diagnostic: Optional[Callable[..., str]] = None,
        timeout: int = 30,
        include_business: bool = True,
        allow_sandbox_access: bool = False,
    ) -> None:
        self.run_adb = run_adb
        self.storage_root = storage_root.rstrip("/")
        self.log = log or (lambda level, message: message)
        self.diagnostic = diagnostic or (lambda *args, **kwargs: "")
        self.timeout = timeout
        self.include_business = include_business
        self.allow_sandbox_access = allow_sandbox_access
        self._discovery_log: List[str] = []

    def discover(self) -> Dict[str, Any]:
        """Return a structured dictionary describing all probed WhatsApp artifacts."""
        report = WhatsAppDiscoveryReport(storage_root=self.storage_root)
        report.android_version = self._query_property("ro.build.version.release")
        report.device_manufacturer = self._query_property("ro.product.manufacturer")
        report.device_model = self._query_property("ro.product.model")
        installed = self._installed_packages()

        for package in self._iter_packages():
            is_installed = package.package_name in installed
            package_info = PackageDiscoveryInfo(
                package_name=package.package_name,
                display_name=package.display_name,
                app_key=package.app_key,
                installed=is_installed,
                app_version=self._package_version(package.package_name) if is_installed else "",
            )

            candidates = self._artifact_candidates(package)
            seen_paths: Set[str] = set()
            for candidate in candidates:
                if candidate.path in seen_paths:
                    continue
                seen_paths.add(candidate.path)
                if is_installed:
                    probed = self._probe_artifact(candidate)
                else:
                    probed = replace(
                        candidate,
                        exists=False,
                        accessible=False,
                        notes="package not installed",
                    )
                    self._record(f"Skipped probe (not installed): {package.package_name} :: {candidate.path}")
                package_info.artifacts.append(probed)
                report.artifacts.append(probed.to_dict())

            report.packages[package.app_key] = package_info

        report.discovery_log = list(self._discovery_log)
        self.log("INFO", f"WhatsApp discovery complete: {len(report.artifacts)} artifacts probed")
        return report.to_dict()

    def _iter_packages(self):
        for config in WHATSAPP_PACKAGES.values():
            if config.active or (self.include_business and config.package_name == "com.whatsapp.w4b"):
                yield config

    def _artifact_candidates(self, package: WhatsAppPackageConfig) -> List[DiscoveredArtifact]:
        candidates: List[DiscoveredArtifact] = []
        candidates.extend(self._database_candidates(package))
        candidates.extend(self._sidecar_candidates(package, WAL_FILENAMES, "wal_file"))
        candidates.extend(self._sidecar_candidates(package, SHM_FILENAMES, "shm_file"))
        candidates.extend(self._encrypted_backup_candidates(package))
        candidates.extend(self._contact_database_candidates(package))
        candidates.extend(self._media_directory_candidates(package))
        candidates.extend(self._backup_directory_candidates(package))
        candidates.extend(self._export_directory_candidates(package))
        return candidates

    def _database_candidates(self, package: WhatsAppPackageConfig) -> List[DiscoveredArtifact]:
        artifacts: List[DiscoveredArtifact] = []
        for base in self._database_bases(package):
            for filename in LIVE_DATABASE_FILENAMES:
                path = f"{base.rstrip('/')}/{filename}"
                artifacts.append(
                    DiscoveredArtifact(
                        artifact_name=filename,
                        artifact_type="sqlite_database",
                        path=path,
                        package_name=package.package_name,
                        app_key=package.app_key,
                    )
                )
        return artifacts

    def _contact_database_candidates(self, package: WhatsAppPackageConfig) -> List[DiscoveredArtifact]:
        artifacts: List[DiscoveredArtifact] = []
        for base in self._database_bases(package):
            for filename in CONTACT_DATABASE_FILENAMES:
                if filename in LIVE_DATABASE_FILENAMES:
                    continue
                path = f"{base.rstrip('/')}/{filename}"
                artifacts.append(
                    DiscoveredArtifact(
                        artifact_name=filename,
                        artifact_type="contact_database",
                        path=path,
                        package_name=package.package_name,
                        app_key=package.app_key,
                    )
                )
        return artifacts

    def _encrypted_backup_candidates(self, package: WhatsAppPackageConfig) -> List[DiscoveredArtifact]:
        artifacts: List[DiscoveredArtifact] = []
        for base in self._database_bases(package):
            for filename in ENCRYPTED_BACKUP_FILENAMES:
                path = f"{base.rstrip('/')}/{filename}"
                artifacts.append(
                    DiscoveredArtifact(
                        artifact_name=filename,
                        artifact_type="encrypted_backup",
                        path=path,
                        package_name=package.package_name,
                        app_key=package.app_key,
                    )
                )
        return artifacts

    def _sidecar_candidates(
        self,
        package: WhatsAppPackageConfig,
        filenames: Tuple[str, ...],
        artifact_type: str,
    ) -> List[DiscoveredArtifact]:
        artifacts: List[DiscoveredArtifact] = []
        for base in self._database_bases(package):
            for filename in filenames:
                path = f"{base.rstrip('/')}/{filename}"
                artifacts.append(
                    DiscoveredArtifact(
                        artifact_name=filename,
                        artifact_type=artifact_type,
                        path=path,
                        package_name=package.package_name,
                        app_key=package.app_key,
                    )
                )
        return artifacts

    def _media_directory_candidates(self, package: WhatsAppPackageConfig) -> List[DiscoveredArtifact]:
        artifacts: List[DiscoveredArtifact] = []
        for label in MEDIA_DIRECTORY_LABELS:
            for path in media_candidate_paths(self.storage_root, package, label):
                artifacts.append(
                    DiscoveredArtifact(
                        artifact_name=label,
                        artifact_type="media_directory",
                        path=path,
                        package_name=package.package_name,
                        app_key=package.app_key,
                    )
                )
        media_roots = (
            f"{self.storage_root}/Android/media/{package.package_name}/{package.media_folder_name}",
            f"{self.storage_root}/{package.media_folder_name}",
        )
        for path in media_roots:
            artifacts.append(
                DiscoveredArtifact(
                    artifact_name=package.media_folder_name,
                    artifact_type="media_directory",
                    path=path,
                    package_name=package.package_name,
                    app_key=package.app_key,
                    notes="Root media folder",
                )
            )
        return artifacts

    def _backup_directory_candidates(self, package: WhatsAppPackageConfig) -> List[DiscoveredArtifact]:
        artifacts: List[DiscoveredArtifact] = []
        roots = [
            f"{self.storage_root}/WhatsApp",
            f"{self.storage_root}/{package.media_folder_name}",
            f"{self.storage_root}/Android/media/{package.package_name}",
            f"{self.storage_root}/Android/media/{package.package_name}/{package.media_folder_name}",
        ]
        for root in roots:
            for suffix in BACKUP_DIRECTORY_PATHS:
                path = f"{root.rstrip('/')}/{suffix}"
                artifacts.append(
                    DiscoveredArtifact(
                        artifact_name=suffix,
                        artifact_type="backup_directory",
                        path=path,
                        package_name=package.package_name,
                        app_key=package.app_key,
                    )
                )
        return artifacts

    def _export_directory_candidates(self, package: WhatsAppPackageConfig) -> List[DiscoveredArtifact]:
        """Probe user-accessible folders where WhatsApp chat exports (.txt) are saved."""
        artifacts: List[DiscoveredArtifact] = []
        for suffix in EXPORT_DIRECTORY_PATHS:
            path = f"{self.storage_root.rstrip('/')}/{suffix}"
            artifacts.append(
                DiscoveredArtifact(
                    artifact_name="Chat Exports",
                    artifact_type="exported_chat",
                    path=path,
                    package_name=package.package_name,
                    app_key=package.app_key,
                    notes="WhatsApp exported chat transcripts",
                )
            )
        return artifacts

    def _database_bases(self, package: WhatsAppPackageConfig) -> Tuple[str, ...]:
        folder = package.media_folder_name
        pkg = package.package_name
        return (
            f"{self.storage_root}/Android/media/{pkg}/{folder}/Databases",
            f"{self.storage_root}/{folder}/Databases",
            f"/data/data/{pkg}/databases",
            f"{self.storage_root}/Android/data/{pkg}/files",
        )

    def _probe_artifact(self, candidate: DiscoveredArtifact) -> DiscoveredArtifact:
        self._record(f"Probing {candidate.artifact_type}: {candidate.path}")
        self.diagnostic("INFO", f"WHATSAPP DISCOVERY START: {candidate.path}")

        if is_sandbox_path(candidate.path) and not self.allow_sandbox_access:
            result = replace(
                candidate,
                exists=False,
                accessible=False,
                notes=FAILURE_SANDBOX_RESTRICTED,
            )
            self._record(f"Inaccessible (sandbox): {candidate.path}")
            self.diagnostic("INFO", f"WHATSAPP DISCOVERY END: {candidate.path} status=sandbox_restricted")
            return result

        try:
            exists = run_shell_path_exists(self.run_adb, candidate.path, self.timeout)
        except Exception as exc:
            reason = classify_adb_failure(exc, candidate.path)
            result = replace(candidate, exists=False, accessible=False, notes=reason)
            self._record(f"Probe failed: {candidate.path} :: {reason}")
            self.diagnostic("WARNING", f"WHATSAPP DISCOVERY END: {candidate.path} status={reason}")
            return result

        if not exists:
            result = replace(candidate, exists=False, accessible=False, notes=FAILURE_MISSING)
            self._record(f"Not found: {candidate.path}")
            self.diagnostic("INFO", f"WHATSAPP DISCOVERY END: {candidate.path} status=missing")
            return result

        size, modified_time, notes = self._file_metadata(candidate.path)
        result = replace(
            candidate,
            exists=True,
            accessible=True,
            size=size,
            modified_time=modified_time,
            notes=notes,
        )
        self._record(f"Found: {candidate.path} size={size}")
        self.diagnostic("INFO", f"WHATSAPP DISCOVERY END: {candidate.path} status=accessible size={size}")
        return result

    def _file_metadata(self, path: str) -> Tuple[int, str, str]:
        size = 0
        modified_time = ""
        notes = ""
        try:
            output = (
                self.run_adb(
                    ["shell", f"stat -c '%s %Y' {quote_shell_path(path)}"],
                    timeout=self.timeout,
                )
                or ""
            ).strip()
            match = re.match(r"(\d+)\s+(\d+)", output)
            if match:
                size = int(match.group(1))
                timestamp = int(match.group(2))
                modified_time = datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M:%S")
                return size, modified_time, notes
        except Exception:
            pass

        try:
            output = (
                self.run_adb(
                    ["shell", f"ls -ld {quote_shell_path(path)}"],
                    timeout=self.timeout,
                )
                or ""
            ).strip()
            if output:
                parts = output.split()
                if len(parts) >= 5 and parts[4].isdigit():
                    size = int(parts[4])
                notes = "metadata from ls"
        except Exception as exc:
            notes = classify_adb_failure(exc, path)

        return size, modified_time, notes

    def _installed_packages(self) -> Set[str]:
        self._record("Listing installed packages")
        try:
            output = self.run_adb(["shell", "pm", "list", "packages"], timeout=self.timeout) or ""
            packages = {
                line.split(":", 1)[1].strip()
                for line in output.splitlines()
                if line.strip().startswith("package:")
            }
            self._record(f"Installed package query returned {len(packages)} entries")
            return packages
        except Exception as exc:
            self._record(f"Installed package query failed: {exc}")
            return set()

    def _package_version(self, package_name: str) -> str:
        self._record(f"Reading app version for {package_name}")
        try:
            output = self.run_adb(["shell", "dumpsys", "package", package_name], timeout=self.timeout) or ""
            for line in output.splitlines():
                if "versionName=" in line:
                    version = line.split("versionName=", 1)[1].strip()
                    self._record(f"{package_name} version={version}")
                    return version
        except Exception as exc:
            self._record(f"Version query failed for {package_name}: {exc}")
        return ""

    def _query_property(self, key: str) -> str:
        self._record(f"Reading device property {key}")
        try:
            value = (self.run_adb(["shell", "getprop", key], timeout=self.timeout) or "").strip()
            return value or ""
        except Exception as exc:
            self._record(f"Property query failed for {key}: {exc}")
            return ""

    def _record(self, message: str) -> None:
        entry = f"[WhatsAppDiscovery] {message}"
        self._discovery_log.append(entry)
        self.log("INFO", entry)
