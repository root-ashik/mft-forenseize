"""Signal package and artifact path configuration.

Primary package: ``org.thoughtcrime.securesms``. Future variants are
defined here but inactive; collectors and parsers iterate
:func:`iter_active_packages` so enabling them later is a one-line change.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Dict, Iterator, List, Optional, Tuple

from core.messaging.targets_api import normalize_artifact_targets_args

if TYPE_CHECKING:
    from core.android.android_profile import AndroidProfile
    from core.android.storage_profiles import StorageLayout


@dataclass(frozen=True)
class SignalPackageConfig:
    """One Android package and its on-device layout hints."""

    package_name: str
    app_key: str
    display_name: str
    media_folder_name: str
    active: bool = True


@dataclass(frozen=True)
class SignalArtifactTarget:
    """One discoverable artifact category for a Signal package."""

    key: str
    label: str
    remote_paths: Tuple[str, ...]
    evidence_subfolder: str


SIGNAL_PACKAGES: Dict[str, SignalPackageConfig] = {
    "org.thoughtcrime.securesms": SignalPackageConfig(
        package_name="org.thoughtcrime.securesms",
        app_key="signal",
        display_name="Signal",
        media_folder_name="Signal",
        active=True,
    ),
    "org.signal.app": SignalPackageConfig(
        package_name="org.signal.app",
        app_key="signal_app",
        display_name="Signal (variant)",
        media_folder_name="Signal",
        active=False,
    ),
}

MEDIA_SUBFOLDERS: Tuple[str, ...] = (
    "Signal Images",
    "Signal Video",
    "Signal Documents",
    "Signal Audio",
    "Signal Voice Notes",
    "Signal Attachments",
    "Signal Avatars",
    "Signal Stickers",
)

DATABASE_FILENAMES: Tuple[str, ...] = (
    "signal.db",
    "database.db",
    "signal.db-wal",
)

KNOWN_DATABASE_NAMES: Tuple[str, ...] = ("signal.db", "database.db")


def iter_active_packages() -> Iterator[SignalPackageConfig]:
    for config in SIGNAL_PACKAGES.values():
        if config.active:
            yield config


def artifact_targets(
    package_or_storage_root: SignalPackageConfig | str,
    package: Optional[SignalPackageConfig] = None,
    *,
    android_profile: Optional["AndroidProfile"] = None,
    storage_layout: Optional["StorageLayout"] = None,
    capability_report: Optional[Dict[str, object]] = None,
    **_ignored: object,
) -> List[SignalArtifactTarget]:
    """Build best-effort remote artifact targets for one package."""
    storage_root, pkg_config = normalize_artifact_targets_args(
        package_or_storage_root,
        package,
        android_profile=android_profile,
        storage_layout=storage_layout,
        capability_report=capability_report,  # type: ignore[arg-type]
    )
    if android_profile is not None and storage_layout is not None:
        from core.android.manufacturer_profiles import resolve_manufacturer_profile
        from core.android.path_providers import SignalPathProvider

        manufacturer = resolve_manufacturer_profile(android_profile.manufacturer, android_profile.brand)
        return SignalPathProvider(android_profile, storage_layout, manufacturer).artifact_targets(
            pkg_config,
            android_profile=android_profile,
            storage_layout=storage_layout,
            capability_report=capability_report,
        )

    root = storage_root.rstrip("/")
    package = pkg_config
    pkg = package.package_name
    media_root = f"{root}/Android/media/{pkg}/{package.media_folder_name}"
    legacy_media_root = f"{root}/{package.media_folder_name}"

    media_paths: List[str] = [f"{media_root}/{sub}" for sub in MEDIA_SUBFOLDERS]
    media_paths.extend(f"{legacy_media_root}/{sub}" for sub in MEDIA_SUBFOLDERS)

    return [
        SignalArtifactTarget(
            key=f"{pkg}.media",
            label=f"{package.display_name} Media",
            remote_paths=tuple(media_paths),
            evidence_subfolder="signal_media",
        ),
        SignalArtifactTarget(
            key=f"{pkg}.attachments",
            label=f"{package.display_name} Attachments",
            remote_paths=(
                f"/data/data/{pkg}/files/attachments",
                f"{media_root}/Signal Attachments",
            ),
            evidence_subfolder="signal_media",
        ),
        SignalArtifactTarget(
            key=f"{pkg}.avatars",
            label=f"{package.display_name} Avatars",
            remote_paths=(
                f"/data/data/{pkg}/files/avatars",
                f"{media_root}/Signal Avatars",
            ),
            evidence_subfolder="signal_media",
        ),
        SignalArtifactTarget(
            key=f"{pkg}.databases",
            label=f"{package.display_name} Databases",
            remote_paths=(
                f"/data/data/{pkg}/databases",
                f"/data/data/{pkg}/files",
            ),
            evidence_subfolder="signal_databases",
        ),
        SignalArtifactTarget(
            key=f"{pkg}.cache",
            label=f"{package.display_name} Cache",
            remote_paths=(f"/data/data/{pkg}/cache",),
            evidence_subfolder="signal_documents",
        ),
        SignalArtifactTarget(
            key=f"{pkg}.preferences",
            label=f"{package.display_name} Settings",
            remote_paths=(f"/data/data/{pkg}/shared_prefs",),
            evidence_subfolder="signal_documents",
        ),
        SignalArtifactTarget(
            key=f"{pkg}.logs",
            label=f"{package.display_name} Logs",
            remote_paths=(
                f"/data/data/{pkg}/files/logs",
                f"{media_root}/Logs",
            ),
            evidence_subfolder="logs",
        ),
        SignalArtifactTarget(
            key=f"{pkg}.backups",
            label=f"{package.display_name} Backups",
            remote_paths=(
                f"{root}/Download/Signal",
                f"{root}/Documents/Signal",
                f"{media_root}/Backups",
            ),
            evidence_subfolder="signal_documents",
        ),
    ]
