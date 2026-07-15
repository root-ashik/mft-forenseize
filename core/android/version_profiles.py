"""Android version behaviour profiles (Phase 10.1)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple


@dataclass(frozen=True)
class VersionProfile:
    key: str
    min_sdk: int
    max_sdk: int
    scoped_storage_enforced: bool
    legacy_external_paths: bool
    notes: str = ""


VERSION_PROFILES: Tuple[VersionProfile, ...] = (
    VersionProfile("android_10", 29, 29, True, True, "Scoped storage introduced."),
    VersionProfile("android_11", 30, 30, True, False, "Scoped storage enforced."),
    VersionProfile("android_12", 31, 32, True, False, "Privacy dashboard era."),
    VersionProfile("android_13", 33, 33, True, False, "Granular media permissions."),
    VersionProfile("android_14", 34, 34, True, False, "Selected photos access."),
    VersionProfile("android_15", 35, 99, True, False, "Latest production target."),
    VersionProfile("legacy", 0, 28, False, True, "Pre-scoped-storage devices."),
    VersionProfile("unknown", 0, 99, True, False, "Fallback when SDK unknown."),
)


def resolve_version_profile(sdk: int) -> VersionProfile:
    if sdk <= 0:
        return next(p for p in VERSION_PROFILES if p.key == "unknown")
    for profile in VERSION_PROFILES:
        if profile.min_sdk <= sdk <= profile.max_sdk:
            return profile
    if sdk >= 35:
        return next(p for p in VERSION_PROFILES if p.key == "android_15")
    return next(p for p in VERSION_PROFILES if p.key == "unknown")


VERSION_TEST_MATRIX: Dict[str, Dict[str, object]] = {
    "android_10": {"sdk": 29, "manufacturers": ("motorola", "samsung", "xiaomi")},
    "android_11": {"sdk": 30, "manufacturers": ("google", "oneplus", "oppo")},
    "android_12": {"sdk": 31, "manufacturers": ("samsung", "motorola", "vivo")},
    "android_13": {"sdk": 33, "manufacturers": ("google", "samsung", "realme")},
    "android_14": {"sdk": 34, "manufacturers": ("google", "motorola", "nothing")},
    "android_15": {"sdk": 35, "manufacturers": ("google", "samsung", "oneplus")},
}
