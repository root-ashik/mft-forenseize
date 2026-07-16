"""Telegram package and artifact path configuration.

Primary package: ``org.telegram.messenger``. ``org.thunderdog.challegram``
(Telegram X) is defined here for future support; collectors and parsers
iterate :func:`iter_active_packages` so enabling Telegram X later is a
one-line activation change.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Dict, Iterator, List, Optional, Tuple

from core.messaging.targets_api import normalize_artifact_targets_args

if TYPE_CHECKING:
    from core.android.android_profile import AndroidProfile
    from core.android.storage_profiles import StorageLayout


@dataclass(frozen=True)
class TelegramPackageConfig:
    """One Android package and its on-device layout hints."""

    package_name: str
    app_key: str
    display_name: str
    media_folder_name: str
    active: bool = True


@dataclass(frozen=True)
class TelegramArtifactTarget:
    """One discoverable artifact category for a Telegram package."""

    key: str
    label: str
    remote_paths: Tuple[str, ...]
    evidence_subfolder: str


TELEGRAM_PACKAGES: Dict[str, TelegramPackageConfig] = {
    "org.telegram.messenger": TelegramPackageConfig(
        package_name="org.telegram.messenger",
        app_key="telegram",
        display_name="Telegram",
        media_folder_name="Telegram",
        active=True,
    ),
    "org.thunderdog.challegram": TelegramPackageConfig(
        package_name="org.thunderdog.challegram",
        app_key="telegram_x",
        display_name="Telegram X",
        media_folder_name="Telegram",
        active=True,
    ),
}

MEDIA_SUBFOLDERS: Tuple[str, ...] = (
    "Telegram Images",
    "Telegram Video",
    "Telegram Documents",
    "Telegram Audio",
    "Telegram Voice Messages",
    "Telegram Animated Gifs",
    "Telegram Stickers",
    "Telegram Profile Photos",
)

DATABASE_FILENAMES: Tuple[str, ...] = (
    "cache4.db",
    "maincache.db",
    "telegram.db",
)

DATABASE_SIDECAR_SUFFIXES: Tuple[str, ...] = ("-wal", "-shm", "-journal")

KNOWN_DATABASE_NAMES: Tuple[str, ...] = ("cache4.db", "maincache.db", "telegram.db")

ACCOUNT_FOLDER_PREFIX = "account"


def iter_active_packages() -> Iterator[TelegramPackageConfig]:
    for config in TELEGRAM_PACKAGES.values():
        if config.active:
            yield config


def artifact_targets(
    package_or_storage_root: TelegramPackageConfig | str,
    package: Optional[TelegramPackageConfig] = None,
    *,
    android_profile: Optional["AndroidProfile"] = None,
    storage_layout: Optional["StorageLayout"] = None,
    capability_report: Optional[Dict[str, object]] = None,
    **_ignored: object,
) -> List[TelegramArtifactTarget]:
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
        from core.android.path_providers import TelegramPathProvider

        manufacturer = resolve_manufacturer_profile(android_profile.manufacturer, android_profile.brand)
        return TelegramPathProvider(android_profile, storage_layout, manufacturer).artifact_targets(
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
        TelegramArtifactTarget(
            key=f"{pkg}.media",
            label=f"{package.display_name} Media",
            remote_paths=tuple(media_paths),
            evidence_subfolder="telegram_media",
        ),
        TelegramArtifactTarget(
            key=f"{pkg}.trash",
            label=f"{package.display_name} Trash",
            remote_paths=(
                f"{media_root}/.Trash",
                f"{legacy_media_root}/.Trash",
            ),
            evidence_subfolder="telegram_media",
        ),
        TelegramArtifactTarget(
            key=f"{pkg}.databases",
            label=f"{package.display_name} Databases",
            remote_paths=(
                f"/data/data/{pkg}/files",
                f"/data/data/{pkg}/databases",
                f"{media_root}/Databases",
                f"{legacy_media_root}/Databases",
            ),
            evidence_subfolder="telegram_databases",
        ),
        TelegramArtifactTarget(
            key=f"{pkg}.cache",
            label=f"{package.display_name} Cache",
            remote_paths=(
                f"/data/data/{pkg}/cache",
                f"{media_root}/Cache",
            ),
            evidence_subfolder="telegram_documents",
        ),
        TelegramArtifactTarget(
            key=f"{pkg}.preferences",
            label=f"{package.display_name} Preferences",
            remote_paths=(f"/data/data/{pkg}/shared_prefs",),
            evidence_subfolder="telegram_documents",
        ),
        TelegramArtifactTarget(
            key=f"{pkg}.logs",
            label=f"{package.display_name} Logs",
            remote_paths=(
                f"{media_root}/Logs",
                f"{legacy_media_root}/Logs",
                f"/data/data/{pkg}/files/logs",
            ),
            evidence_subfolder="logs",
        ),
        TelegramArtifactTarget(
            key=f"{pkg}.exports",
            label=f"{package.display_name} Exports",
            remote_paths=(
                f"{root}/Download/Telegram",
                f"{root}/Documents/Telegram",
                f"{media_root}/Export",
            ),
            evidence_subfolder="telegram_documents",
        ),
    ]
