"""Mozilla Firefox package and artifact configuration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterator, List, Tuple

from core.browser.chromium_config import BrowserArtifactTarget


@dataclass(frozen=True)
class FirefoxPackageConfig:
    package_name: str
    app_key: str
    display_name: str
    active: bool = True


FIREFOX_PACKAGES: Dict[str, FirefoxPackageConfig] = {
    "org.mozilla.firefox": FirefoxPackageConfig("org.mozilla.firefox", "firefox", "Mozilla Firefox", True),
}

FIREFOX_DATABASE_FILENAMES: Tuple[str, ...] = (
    "places.sqlite",
    "cookies.sqlite",
    "formhistory.sqlite",
    "favicons.sqlite",
    "sessionstore.jsonlz4",
    "sessionstore-backups",
    "prefs.js",
    "extensions.json",
)


def firefox_artifact_targets(storage_root: str, package: FirefoxPackageConfig) -> List[BrowserArtifactTarget]:
    del storage_root
    pkg = package.package_name
    profile_roots = (
        f"/data/data/{pkg}/files/mozilla",
        f"/data/data/{pkg}/app_mozbrowser",
    )
    db_paths = tuple(f"{base}/{name}" for base in profile_roots for name in FIREFOX_DATABASE_FILENAMES[:4])
    meta_paths = tuple(f"{base}/{name}" for base in profile_roots for name in FIREFOX_DATABASE_FILENAMES[4:])
    return [
        BrowserArtifactTarget(
            key=f"{pkg}.databases",
            label=f"{package.display_name} Databases",
            remote_paths=db_paths,
            evidence_subfolder=f"{package.app_key}_databases",
        ),
        BrowserArtifactTarget(
            key=f"{pkg}.sessions",
            label=f"{package.display_name} Sessions",
            remote_paths=meta_paths,
            evidence_subfolder=f"{package.app_key}_documents",
        ),
        BrowserArtifactTarget(
            key=f"{pkg}.preferences",
            label=f"{package.display_name} Preferences",
            remote_paths=tuple(f"{base}/prefs.js" for base in profile_roots),
            evidence_subfolder=f"{package.app_key}_documents",
        ),
        BrowserArtifactTarget(
            key=f"{pkg}.extensions",
            label=f"{package.display_name} Extensions Metadata",
            remote_paths=tuple(f"{base}/extensions.json" for base in profile_roots),
            evidence_subfolder=f"{package.app_key}_documents",
        ),
        BrowserArtifactTarget(
            key=f"{pkg}.cache",
            label=f"{package.display_name} Cache Metadata",
            remote_paths=(f"/data/data/{pkg}/cache",),
            evidence_subfolder=f"{package.app_key}_cache",
        ),
    ]


def iter_active_firefox_packages() -> Iterator[FirefoxPackageConfig]:
    for config in FIREFOX_PACKAGES.values():
        if config.active:
            yield config
