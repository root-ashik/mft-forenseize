"""Facebook Messenger package and artifact path configuration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Dict, Iterator, List, Optional, Tuple

from core.messaging.targets_api import normalize_artifact_targets_args

if TYPE_CHECKING:
    from core.android.android_profile import AndroidProfile
    from core.android.storage_profiles import StorageLayout


@dataclass(frozen=True)
class MessengerPackageConfig:
    package_name: str
    app_key: str
    display_name: str
    media_folder_name: str
    active: bool = True


@dataclass(frozen=True)
class MessengerArtifactTarget:
    key: str
    label: str
    remote_paths: Tuple[str, ...]
    evidence_subfolder: str


MESSENGER_PACKAGES: Dict[str, MessengerPackageConfig] = {
    "com.facebook.orca": MessengerPackageConfig(
        package_name="com.facebook.orca",
        app_key="messenger",
        display_name="Facebook Messenger",
        media_folder_name="Messenger",
        active=True,
    ),
    "com.facebook.lite": MessengerPackageConfig(
        package_name="com.facebook.lite",
        app_key="messenger_lite",
        display_name="Messenger Lite",
        media_folder_name="Messenger",
        active=False,
    ),
}

MEDIA_SUBFOLDERS: Tuple[str, ...] = (
    "Messenger Images",
    "Messenger Video",
    "Messenger Audio",
    "Messenger Voice Notes",
    "Messenger Documents",
    "Messenger Attachments",
    "Messenger Stickers",
    "Messenger Gifs",
    "Messenger Avatars",
)

DATABASE_FILENAMES: Tuple[str, ...] = ("threads_db2", "messenger.db", "inbox.db", "database.db")
KNOWN_DATABASE_NAMES: Tuple[str, ...] = ("threads_db2", "messenger.db", "inbox.db", "database.db")


def iter_active_packages() -> Iterator[MessengerPackageConfig]:
    for config in MESSENGER_PACKAGES.values():
        if config.active:
            yield config


def artifact_targets(
    package_or_storage_root: MessengerPackageConfig | str,
    package: Optional[MessengerPackageConfig] = None,
    *,
    android_profile: Optional["AndroidProfile"] = None,
    storage_layout: Optional["StorageLayout"] = None,
    capability_report: Optional[Dict[str, object]] = None,
    **_ignored: object,
) -> List[MessengerArtifactTarget]:
    storage_root, package = normalize_artifact_targets_args(
        package_or_storage_root,
        package,
        android_profile=android_profile,
        storage_layout=storage_layout,
        capability_report=capability_report,  # type: ignore[arg-type]
    )
    root = storage_root.rstrip("/")
    pkg = package.package_name
    media_root = f"{root}/Android/media/{pkg}/{package.media_folder_name}"
    legacy_media_root = f"{root}/{package.media_folder_name}"
    media_paths: List[str] = [f"{media_root}/{sub}" for sub in MEDIA_SUBFOLDERS]
    media_paths.extend(f"{legacy_media_root}/{sub}" for sub in MEDIA_SUBFOLDERS)

    return [
        MessengerArtifactTarget(
            key=f"{pkg}.media",
            label=f"{package.display_name} Media",
            remote_paths=tuple(media_paths),
            evidence_subfolder="messenger_media",
        ),
        MessengerArtifactTarget(
            key=f"{pkg}.attachments",
            label=f"{package.display_name} Attachments",
            remote_paths=(
                f"/data/data/{pkg}/files/attachments",
                f"{media_root}/Messenger Attachments",
            ),
            evidence_subfolder="messenger_media",
        ),
        MessengerArtifactTarget(
            key=f"{pkg}.avatars",
            label=f"{package.display_name} Avatars",
            remote_paths=(
                f"/data/data/{pkg}/files/avatars",
                f"{media_root}/Messenger Avatars",
            ),
            evidence_subfolder="messenger_media",
        ),
        MessengerArtifactTarget(
            key=f"{pkg}.databases",
            label=f"{package.display_name} Databases",
            remote_paths=(f"/data/data/{pkg}/databases", f"/data/data/{pkg}/files"),
            evidence_subfolder="messenger_databases",
        ),
        MessengerArtifactTarget(
            key=f"{pkg}.cache",
            label=f"{package.display_name} Cache",
            remote_paths=(f"/data/data/{pkg}/cache",),
            evidence_subfolder="messenger_documents",
        ),
        MessengerArtifactTarget(
            key=f"{pkg}.preferences",
            label=f"{package.display_name} Settings",
            remote_paths=(f"/data/data/{pkg}/shared_prefs",),
            evidence_subfolder="messenger_documents",
        ),
        MessengerArtifactTarget(
            key=f"{pkg}.logs",
            label=f"{package.display_name} Logs",
            remote_paths=(f"/data/data/{pkg}/files/logs", f"{media_root}/Logs"),
            evidence_subfolder="logs",
        ),
        MessengerArtifactTarget(
            key=f"{pkg}.profile",
            label=f"{package.display_name} Profile Metadata",
            remote_paths=(f"/data/data/{pkg}/files/profile",),
            evidence_subfolder="messenger_documents",
        ),
    ]
