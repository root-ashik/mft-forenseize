"""WhatsApp source discovery — probe every candidate artifact location."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Optional, Set, Tuple

from core.acquisition.shell_utils import (
    FAILURE_MISSING,
    FAILURE_SANDBOX_RESTRICTED,
    classify_adb_failure,
    is_sandbox_path,
    run_shell_find_files,
    run_shell_path_exists,
)
from core.messaging.whatsapp_config import (
    DATABASE_FILENAMES,
    MEDIA_SUBFOLDERS,
    WHATSAPP_PACKAGES,
    WhatsAppPackageConfig,
    media_candidate_paths,
)

# Extended categories beyond base whatsapp_config (Phase 8.1).
EXTRA_MEDIA_SUBFOLDERS: Tuple[str, ...] = (
    "WhatsApp Status",
    ".Statuses",
    "Avatars",
    "WhatsApp Stickers",
)

DATABASE_SIDEcars: Tuple[str, ...] = (
    "msgstore.db-wal",
    "msgstore.db-shm",
    "msgstore.db-journal",
    "wa.db-wal",
    "wa.db-shm",
)

CRYPT_PATTERNS: Tuple[str, ...] = (
    "msgstore.db.crypt12",
    "msgstore.db.crypt14",
    "msgstore.db.crypt15",
)

BACKUP_CANDIDATES: Tuple[str, ...] = (
    "Backups",
    "backup",
    "Databases",
)


@dataclass
class ChatSourceCandidate:
    """One probed WhatsApp artifact location."""

    category: str
    label: str
    remote_path: str
    package_name: str
    app_key: str
    accessible: bool = False
    estimated_files: int = 0
    reason_unavailable: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "category": self.category,
            "label": self.label,
            "remote_path": self.remote_path,
            "package_name": self.package_name,
            "app_key": self.app_key,
            "accessible": self.accessible,
            "estimated_files": self.estimated_files,
            "reason_unavailable": self.reason_unavailable,
            "metadata": self.metadata,
        }


def iter_whatsapp_packages(*, include_business: bool = True) -> Iterator[WhatsAppPackageConfig]:
    """Yield WhatsApp packages for discovery (includes Business when requested)."""
    for config in WHATSAPP_PACKAGES.values():
        if config.active or (include_business and config.package_name == "com.whatsapp.w4b"):
            yield config


def _installed_packages(run_adb: Callable[..., str], timeout: int) -> Set[str]:
    try:
        output = run_adb(["shell", "pm", "list", "packages"], timeout=timeout) or ""
        return {line.split(":", 1)[1] for line in output.splitlines() if line.strip().startswith("package:")}
    except Exception:
        return set()


def _probe_path(run_adb: Callable[..., str], path: str, timeout: int) -> Tuple[bool, int, Optional[str]]:
    if is_sandbox_path(path):
        return False, 0, FAILURE_SANDBOX_RESTRICTED
    if not run_shell_path_exists(run_adb, path, timeout):
        return False, 0, FAILURE_MISSING
    try:
        files, reason = run_shell_find_files(run_adb, path, timeout)
        if reason:
            return False, 0, reason
        return True, len(files), None
    except Exception as exc:
        return False, 0, classify_adb_failure(exc, path)


def _media_candidates(storage_root: str, package: WhatsAppPackageConfig) -> List[Tuple[str, str]]:
    """Return (category_key, remote_path) for all media subfolders."""
    pairs: List[Tuple[str, str]] = []
    all_subfolders = list(MEDIA_SUBFOLDERS) + list(EXTRA_MEDIA_SUBFOLDERS)
    for subfolder in all_subfolders:
        category = subfolder.lower().replace(" ", "_").replace(".", "")
        for path in media_candidate_paths(storage_root, package, subfolder):
            pairs.append((f"media.{category}", path))
    return pairs


def _database_candidates(storage_root: str, package: WhatsAppPackageConfig) -> List[ChatSourceCandidate]:
    root = storage_root.rstrip("/")
    pkg = package.package_name
    folder = package.media_folder_name
    bases = [
        f"{root}/Android/media/{pkg}/{folder}/Databases",
        f"{root}/{folder}/Databases",
        f"/data/data/{pkg}/databases",
        f"{root}/Android/data/{pkg}/files",
    ]
    candidates: List[ChatSourceCandidate] = []
    for base in bases:
        for filename in DATABASE_FILENAMES + CRYPT_PATTERNS:
            candidates.append(
                ChatSourceCandidate(
                    category="databases",
                    label=f"Database {filename}",
                    remote_path=f"{base.rstrip('/')}/{filename}",
                    package_name=pkg,
                    app_key=package.app_key,
                    metadata={"filename": filename, "base_path": base},
                )
            )
        for sidecar in DATABASE_SIDEcars:
            candidates.append(
                ChatSourceCandidate(
                    category="wal" if "wal" in sidecar else "shm" if "shm" in sidecar else "journal",
                    label=sidecar,
                    remote_path=f"{base.rstrip('/')}/{sidecar}",
                    package_name=pkg,
                    app_key=package.app_key,
                    metadata={"sidecar": True, "parent_base": base},
                )
            )
    return candidates


def _backup_candidates(storage_root: str, package: WhatsAppPackageConfig) -> List[ChatSourceCandidate]:
    root = storage_root.rstrip("/")
    pkg = package.package_name
    paths = [
        f"{root}/WhatsApp/Backups/{pkg}",
        f"{root}/WhatsApp/Backups",
        f"{root}/Android/media/{pkg}/Backups",
        f"{root}/{package.media_folder_name}/Backups",
        f"{root}/WhatsApp/Databases",
    ]
    candidates: List[ChatSourceCandidate] = []
    for path in paths:
        candidates.append(
            ChatSourceCandidate(
                category="backups",
                label="Incremental backup",
                remote_path=path,
                package_name=pkg,
                app_key=package.app_key,
                metadata={"backup": True},
            )
        )
    return candidates


def _preferences_candidates(package: WhatsAppPackageConfig) -> List[ChatSourceCandidate]:
    pkg = package.package_name
    return [
        ChatSourceCandidate(
            category="preferences",
            label="Shared preferences",
            remote_path=f"/data/data/{pkg}/shared_prefs",
            package_name=pkg,
            app_key=package.app_key,
        ),
        ChatSourceCandidate(
            category="preferences",
            label="Account sync",
            remote_path=f"/data/data/{pkg}/files/accounts",
            package_name=pkg,
            app_key=package.app_key,
        ),
    ]


def _logs_candidates(storage_root: str, package: WhatsAppPackageConfig) -> List[ChatSourceCandidate]:
    root = storage_root.rstrip("/")
    pkg = package.package_name
    folder = package.media_folder_name
    paths = [
        f"{root}/Android/media/{pkg}/{folder}/Logs",
        f"{root}/{folder}/Logs",
        f"/data/data/{pkg}/files/logs",
    ]
    return [
        ChatSourceCandidate(
            category="logs",
            label="Application logs",
            remote_path=path,
            package_name=pkg,
            app_key=package.app_key,
        )
        for path in paths
    ]


def _legacy_candidates(storage_root: str, package: WhatsAppPackageConfig) -> List[ChatSourceCandidate]:
    root = storage_root.rstrip("/")
    pkg = package.package_name
    paths = [
        f"{root}/WhatsApp",
        f"{root}/{package.media_folder_name}",
        f"{root}/Android/media/{pkg}",
        f"{root}/Android/data/{pkg}",
    ]
    return [
        ChatSourceCandidate(
            category="legacy",
            label="Legacy folder",
            remote_path=path,
            package_name=pkg,
            app_key=package.app_key,
            metadata={"legacy": True},
        )
        for path in paths
    ]


def discover_whatsapp_sources(
    run_adb: Callable[..., str],
    storage_root: str,
    *,
    timeout: int = 30,
    include_business: bool = True,
) -> Dict[str, Any]:
    """Discover every possible WhatsApp artifact by probing candidate paths."""
    installed = _installed_packages(run_adb, timeout)
    all_candidates: List[ChatSourceCandidate] = []
    packages_report: Dict[str, Any] = {}

    for package in iter_whatsapp_packages(include_business=include_business):
        is_installed = package.package_name in installed
        package_candidates: List[ChatSourceCandidate] = []

        if is_installed:
            for category_key, path in _media_candidates(storage_root, package):
                label = category_key.replace("media.", "").replace("_", " ").title()
                package_candidates.append(
                    ChatSourceCandidate(
                        category="media",
                        label=label,
                        remote_path=path,
                        package_name=package.package_name,
                        app_key=package.app_key,
                        metadata={"media_subcategory": category_key},
                    )
                )
            package_candidates.extend(_database_candidates(storage_root, package))
            package_candidates.extend(_backup_candidates(storage_root, package))
            package_candidates.extend(_preferences_candidates(package))
            package_candidates.extend(_logs_candidates(storage_root, package))
            package_candidates.extend(_legacy_candidates(storage_root, package))

        seen_paths: Set[str] = set()
        for candidate in package_candidates:
            if candidate.remote_path in seen_paths:
                continue
            seen_paths.add(candidate.remote_path)
            if is_installed:
                accessible, count, reason = _probe_path(run_adb, candidate.remote_path, timeout)
                candidate.accessible = accessible
                candidate.estimated_files = count
                candidate.reason_unavailable = reason
            else:
                candidate.reason_unavailable = "app not installed"
            all_candidates.append(candidate)

        packages_report[package.app_key] = {
            "installed": is_installed,
            "display_name": package.display_name,
            "package_name": package.package_name,
            "candidate_count": len([c for c in package_candidates if c.remote_path in seen_paths]),
        }

    return {
        "storage_root": storage_root,
        "sources": [c.to_dict() for c in all_candidates],
        "packages": packages_report,
        "total_candidates": len(all_candidates),
        "accessible_count": sum(1 for c in all_candidates if c.accessible),
    }
