"""Instagram Direct package and artifact path configuration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterator, List, Tuple


@dataclass(frozen=True)
class InstagramPackageConfig:
    package_name: str
    app_key: str
    display_name: str
    media_folder_name: str
    active: bool = True


@dataclass(frozen=True)
class InstagramArtifactTarget:
    key: str
    label: str
    remote_paths: Tuple[str, ...]
    evidence_subfolder: str


INSTAGRAM_PACKAGES: Dict[str, InstagramPackageConfig] = {
    "com.instagram.android": InstagramPackageConfig(
        package_name="com.instagram.android",
        app_key="instagram",
        display_name="Instagram",
        media_folder_name="Instagram",
        active=True,
    ),
    "com.instagram.lite": InstagramPackageConfig(
        package_name="com.instagram.lite",
        app_key="instagram_lite",
        display_name="Instagram Lite",
        media_folder_name="Instagram",
        active=False,
    ),
}

MEDIA_SUBFOLDERS: Tuple[str, ...] = (
    "Instagram Images",
    "Instagram Video",
    "Instagram Audio",
    "Instagram Voice Notes",
    "Instagram Direct",
    "Instagram Attachments",
    "Instagram Avatars",
)

DATABASE_FILENAMES: Tuple[str, ...] = ("direct.db", "instagram.db", "database.db")
KNOWN_DATABASE_NAMES: Tuple[str, ...] = ("direct.db", "instagram.db", "database.db")


def iter_active_packages() -> Iterator[InstagramPackageConfig]:
    for config in INSTAGRAM_PACKAGES.values():
        if config.active:
            yield config


def artifact_targets(storage_root: str, package: InstagramPackageConfig) -> List[InstagramArtifactTarget]:
    root = storage_root.rstrip("/")
    pkg = package.package_name
    media_root = f"{root}/Android/media/{pkg}/{package.media_folder_name}"
    legacy_media_root = f"{root}/{package.media_folder_name}"
    media_paths: List[str] = [f"{media_root}/{sub}" for sub in MEDIA_SUBFOLDERS]
    media_paths.extend(f"{legacy_media_root}/{sub}" for sub in MEDIA_SUBFOLDERS)

    return [
        InstagramArtifactTarget(
            key=f"{pkg}.media",
            label=f"{package.display_name} Media",
            remote_paths=tuple(media_paths),
            evidence_subfolder="instagram_media",
        ),
        InstagramArtifactTarget(
            key=f"{pkg}.attachments",
            label=f"{package.display_name} Attachments",
            remote_paths=(
                f"/data/data/{pkg}/files/attachments",
                f"{media_root}/Instagram Attachments",
            ),
            evidence_subfolder="instagram_media",
        ),
        InstagramArtifactTarget(
            key=f"{pkg}.avatars",
            label=f"{package.display_name} Avatars",
            remote_paths=(
                f"/data/data/{pkg}/files/avatars",
                f"{media_root}/Instagram Avatars",
            ),
            evidence_subfolder="instagram_media",
        ),
        InstagramArtifactTarget(
            key=f"{pkg}.databases",
            label=f"{package.display_name} Databases",
            remote_paths=(f"/data/data/{pkg}/databases", f"/data/data/{pkg}/files"),
            evidence_subfolder="instagram_databases",
        ),
        InstagramArtifactTarget(
            key=f"{pkg}.cache",
            label=f"{package.display_name} Cache",
            remote_paths=(f"/data/data/{pkg}/cache",),
            evidence_subfolder="instagram_documents",
        ),
        InstagramArtifactTarget(
            key=f"{pkg}.preferences",
            label=f"{package.display_name} Settings",
            remote_paths=(f"/data/data/{pkg}/shared_prefs",),
            evidence_subfolder="instagram_documents",
        ),
        InstagramArtifactTarget(
            key=f"{pkg}.logs",
            label=f"{package.display_name} Logs",
            remote_paths=(f"/data/data/{pkg}/files/logs", f"{media_root}/Logs"),
            evidence_subfolder="logs",
        ),
        InstagramArtifactTarget(
            key=f"{pkg}.profile",
            label=f"{package.display_name} Profile Metadata",
            remote_paths=(f"/data/data/{pkg}/files/profile",),
            evidence_subfolder="instagram_documents",
        ),
    ]
