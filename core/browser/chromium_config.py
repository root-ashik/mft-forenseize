"""Shared Chromium browser package and artifact configuration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterator, List, Tuple


@dataclass(frozen=True)
class BrowserPackageConfig:
    package_name: str
    app_key: str
    display_name: str
    profile_dir: str
    active: bool = True


@dataclass(frozen=True)
class BrowserArtifactTarget:
    key: str
    label: str
    remote_paths: Tuple[str, ...]
    evidence_subfolder: str


CHROMIUM_DATABASE_FILENAMES: Tuple[str, ...] = (
    "History",
    "Cookies",
    "Login Data",
    "Bookmarks",
    "Web Data",
    "Favicons",
    "Top Sites",
    "Current Session",
    "Last Session",
    "Preferences",
    "Extension Cookies",
)

CHROMIUM_PREFERENCE_FILES: Tuple[str, ...] = ("Preferences", "Secure Preferences")


def chromium_artifact_targets(storage_root: str, package: BrowserPackageConfig) -> List[BrowserArtifactTarget]:
    root = storage_root.rstrip("/")
    pkg = package.package_name
    profile_roots = (
        f"/data/data/{pkg}/app_chrome/Default",
        f"/data/data/{pkg}/app_defaultprofile/Default",
        f"/data/data/{pkg}/app_chrome",
    )
    if package.app_key == "samsung_internet":
        profile_roots = profile_roots + (
            f"/data/data/{pkg}/app_sbrowser/Default",
            f"/data/data/{pkg}/app_sbrowser",
        )
    db_paths = tuple(f"{base}/{name}" for base in profile_roots for name in CHROMIUM_DATABASE_FILENAMES)
    pref_paths = tuple(f"{base}/{name}" for base in profile_roots for name in CHROMIUM_PREFERENCE_FILES)
    cache_paths = (
        f"/data/data/{pkg}/cache",
        f"/data/data/{pkg}/app_chrome/Default/Cache",
        f"/data/data/{pkg}/app_defaultprofile/Default/Cache",
        f"{root}/Android/data/{pkg}/cache",
        f"{root}/Android/data/{pkg}/files",
    )
    extension_paths = (
        f"/data/data/{pkg}/app_chrome/Default/Extensions",
        f"/data/data/{pkg}/app_defaultprofile/Default/Extensions",
    )
    scoped_paths = (
        f"{root}/Android/data/{pkg}",
        f"{root}/Android/data/{pkg}/files",
        f"{root}/Android/data/{pkg}/cache",
    )

    return [
        BrowserArtifactTarget(
            key=f"{pkg}.history",
            label=f"{package.display_name} History Databases",
            remote_paths=db_paths,
            evidence_subfolder=f"{package.app_key}_databases",
        ),
        BrowserArtifactTarget(
            key=f"{pkg}.preferences",
            label=f"{package.display_name} Preferences",
            remote_paths=pref_paths,
            evidence_subfolder=f"{package.app_key}_documents",
        ),
        BrowserArtifactTarget(
            key=f"{pkg}.cache",
            label=f"{package.display_name} Cache Metadata",
            remote_paths=cache_paths,
            evidence_subfolder=f"{package.app_key}_cache",
        ),
        BrowserArtifactTarget(
            key=f"{pkg}.extensions",
            label=f"{package.display_name} Extensions Metadata",
            remote_paths=extension_paths,
            evidence_subfolder=f"{package.app_key}_documents",
        ),
        BrowserArtifactTarget(
            key=f"{pkg}.login_data",
            label=f"{package.display_name} Login Database (acquire only)",
            remote_paths=tuple(f"{base}/Login Data" for base in profile_roots),
            evidence_subfolder=f"{package.app_key}_databases",
        ),
        BrowserArtifactTarget(
            key=f"{pkg}.scoped_storage",
            label=f"{package.display_name} Scoped Storage",
            remote_paths=scoped_paths,
            evidence_subfolder=f"{package.app_key}_documents",
        ),
    ]


CHROMIUM_PACKAGES: Dict[str, BrowserPackageConfig] = {
    "com.android.chrome": BrowserPackageConfig("com.android.chrome", "chrome", "Google Chrome", "Chrome", True),
    "com.microsoft.emmx": BrowserPackageConfig("com.microsoft.emmx", "edge", "Microsoft Edge", "Edge", True),
    "com.brave.browser": BrowserPackageConfig("com.brave.browser", "brave", "Brave", "Brave", True),
    "com.sec.android.app.sbrowser": BrowserPackageConfig(
        "com.sec.android.app.sbrowser", "samsung_internet", "Samsung Internet", "SBrowser", True
    ),
    "com.opera.browser": BrowserPackageConfig("com.opera.browser", "opera", "Opera", "Opera", False),
    "com.vivaldi.browser": BrowserPackageConfig("com.vivaldi.browser", "vivaldi", "Vivaldi", "Vivaldi", False),
}


def iter_active_chromium_packages() -> Iterator[BrowserPackageConfig]:
    for config in CHROMIUM_PACKAGES.values():
        if config.active:
            yield config
