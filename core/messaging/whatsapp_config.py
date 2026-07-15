"""WhatsApp package and artifact path configuration.

Primary package: ``com.whatsapp``. ``com.whatsapp.w4b`` (WhatsApp Business)
is defined here for future support; collectors and parsers iterate
:func:`iter_active_packages` so adding Business support later is a
one-line activation change.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Dict, Iterator, List, Optional, Tuple

if TYPE_CHECKING:
    from core.android.android_profile import AndroidProfile
    from core.android.storage_profiles import StorageLayout


@dataclass(frozen=True)
class WhatsAppPackageConfig:
    """One Android package and its on-device layout hints."""

    package_name: str
    app_key: str
    display_name: str
    media_folder_name: str
    active: bool = True


@dataclass(frozen=True)
class WhatsAppArtifactTarget:
    """One discoverable artifact category for a WhatsApp package."""

    key: str
    label: str
    remote_paths: Tuple[str, ...]
    evidence_subfolder: str


WHATSAPP_PACKAGES: Dict[str, WhatsAppPackageConfig] = {
    "com.whatsapp": WhatsAppPackageConfig(
        package_name="com.whatsapp",
        app_key="whatsapp",
        display_name="WhatsApp",
        media_folder_name="WhatsApp",
        active=True,
    ),
    "com.whatsapp.w4b": WhatsAppPackageConfig(
        package_name="com.whatsapp.w4b",
        app_key="whatsapp_business",
        display_name="WhatsApp Business",
        media_folder_name="WhatsApp Business",
        active=False,
    ),
}

MEDIA_SUBFOLDERS: Tuple[str, ...] = (
    "WhatsApp Images",
    "WhatsApp Video",
    "WhatsApp Documents",
    "WhatsApp Voice Notes",
    "WhatsApp Audio",
    "WhatsApp Animated Gifs",
    "Stickers",
    "WhatsApp Profile Photos",
    "Wall Paper",
)

DATABASE_FILENAMES: Tuple[str, ...] = (
    "msgstore.db",
    "wa.db",
    "msgstore.db.crypt14",
    "msgstore.db.crypt15",
)

KNOWN_DATABASE_NAMES: Tuple[str, ...] = ("msgstore.db", "wa.db")


def iter_active_packages() -> Iterator[WhatsAppPackageConfig]:
    for config in WHATSAPP_PACKAGES.values():
        if config.active:
            yield config


def media_candidate_paths(storage_root: str, package: WhatsAppPackageConfig, subfolder: str) -> Tuple[str, ...]:
    """Return deduplicated candidate remote paths for one WhatsApp media subfolder."""
    root = storage_root.rstrip("/")
    pkg = package.package_name
    folder = package.media_folder_name
    candidates = [
        f"{root}/Android/media/{pkg}/{folder}/Media/{subfolder}",
        f"{root}/{folder}/Media/{subfolder}",
        f"{root}/WhatsApp/Media/{subfolder}",
        f"{root}/Android/media/{pkg}/Media/{subfolder}",
        f"{root}/Android/media/{pkg}/{folder}/{subfolder}",
        f"{root}/{folder}/{subfolder}",
    ]
    seen: set[str] = set()
    ordered: List[str] = []
    for path in candidates:
        if path not in seen:
            seen.add(path)
            ordered.append(path)
    return tuple(ordered)


from core.messaging.targets_api import normalize_artifact_targets_args


def artifact_targets(
    package_or_storage_root: WhatsAppPackageConfig | str,
    package: Optional[WhatsAppPackageConfig] = None,
    *,
    android_profile: Optional["AndroidProfile"] = None,
    storage_layout: Optional["StorageLayout"] = None,
    capability_report: Optional[Dict[str, object]] = None,
    **_ignored: object,
) -> List[WhatsAppArtifactTarget]:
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
        from core.android.path_providers import WhatsAppPathProvider

        manufacturer = resolve_manufacturer_profile(android_profile.manufacturer, android_profile.brand)
        return WhatsAppPathProvider(android_profile, storage_layout, manufacturer).artifact_targets(
            pkg_config,
            android_profile=android_profile,
            storage_layout=storage_layout,
            capability_report=capability_report,
        )

    root = storage_root.rstrip("/")
    pkg = pkg_config.package_name
    package = pkg_config
    media_root = f"{root}/Android/media/{pkg}/{package.media_folder_name}"
    legacy_media_root = f"{root}/{package.media_folder_name}"

    media_paths: List[str] = []
    for sub in MEDIA_SUBFOLDERS:
        media_paths.extend(media_candidate_paths(storage_root, package, sub))

    return [
        WhatsAppArtifactTarget(
            key=f"{pkg}.media",
            label=f"{package.display_name} Media",
            remote_paths=tuple(media_paths),
            evidence_subfolder="whatsapp_media",
        ),
        WhatsAppArtifactTarget(
            key=f"{pkg}.databases",
            label=f"{package.display_name} Databases",
            remote_paths=(
                f"{media_root}/Databases",
                f"{legacy_media_root}/Databases",
                f"/data/data/{pkg}/databases",
            ),
            evidence_subfolder="whatsapp_databases",
        ),
        WhatsAppArtifactTarget(
            key=f"{pkg}.preferences",
            label=f"{package.display_name} Preferences",
            remote_paths=(f"/data/data/{pkg}/shared_prefs",),
            evidence_subfolder="whatsapp_documents",
        ),
        WhatsAppArtifactTarget(
            key=f"{pkg}.logs",
            label=f"{package.display_name} Logs",
            remote_paths=(
                f"{media_root}/Logs",
                f"{legacy_media_root}/Logs",
            ),
            evidence_subfolder="logs",
        ),
        WhatsAppArtifactTarget(
            key=f"{pkg}.backups",
            label=f"{package.display_name} Backups",
            remote_paths=(
                f"{root}/WhatsApp",
                f"{root}/WhatsApp Business",
                f"{root}/Download/WhatsApp",
                f"{root}/Documents/WhatsApp",
                f"{root}/Android/media/{pkg}/Backups",
                f"{media_root}/Backups",
                f"{media_root}/Backups/com.whatsapp",
                f"{media_root}/Databases",
            ),
            evidence_subfolder="whatsapp_documents",
        ),
        WhatsAppArtifactTarget(
            key=f"{pkg}.exports",
            label=f"{package.display_name} Chat Exports",
            remote_paths=(
                f"{root}/Download/WhatsApp",
                f"{root}/Documents/WhatsApp",
                f"{root}/Download",
            ),
            evidence_subfolder="whatsapp_chats",
        ),
    ]
