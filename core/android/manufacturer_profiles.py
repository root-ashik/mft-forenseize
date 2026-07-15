"""Manufacturer-specific acquisition behaviour (Phase 10.1)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class ManufacturerProfile:
    key: str
    display_name: str
    match_names: Tuple[str, ...]
    preferred_storage_paths: Tuple[str, ...] = ()
    media_relative_paths: Tuple[str, ...] = ("DCIM", "Pictures", "Movies", "Music", "Download", "Documents")
    known_restrictions: Tuple[str, ...] = ()
    package_variations: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    notes: str = ""


MANUFACTURER_PROFILES: Dict[str, ManufacturerProfile] = {
    "samsung": ManufacturerProfile(
        key="samsung",
        display_name="Samsung",
        match_names=("samsung",),
        preferred_storage_paths=("/storage/emulated/0", "/sdcard"),
        known_restrictions=("knox_app_data_blocked", "scoped_media_primary"),
        package_variations={"browser": ("com.sec.android.app.sbrowser", "com.android.chrome")},
        notes="Samsung Internet and Knox may block /data/data without elevated access.",
    ),
    "motorola": ManufacturerProfile(
        key="motorola",
        display_name="Motorola",
        match_names=("motorola", "moto"),
        preferred_storage_paths=("/storage/emulated/0", "/sdcard"),
        notes="Near-stock Android; primary validation target.",
    ),
    "google": ManufacturerProfile(
        key="google",
        display_name="Google Pixel",
        match_names=("google", "pixel"),
        preferred_storage_paths=("/storage/emulated/0", "/sdcard"),
        notes="Stock Android reference behaviour.",
    ),
    "xiaomi": ManufacturerProfile(
        key="xiaomi",
        display_name="Xiaomi",
        match_names=("xiaomi", "redmi", "poco"),
        preferred_storage_paths=("/storage/emulated/0", "/sdcard"),
        known_restrictions=("miui_background_restrictions",),
        package_variations={"whatsapp": ("com.whatsapp", "com.whatsapp.w4b")},
    ),
    "oneplus": ManufacturerProfile(
        key="oneplus",
        display_name="OnePlus",
        match_names=("oneplus", "one plus"),
        preferred_storage_paths=("/storage/emulated/0", "/sdcard"),
    ),
    "oppo": ManufacturerProfile(
        key="oppo",
        display_name="Oppo",
        match_names=("oppo",),
        preferred_storage_paths=("/storage/emulated/0", "/sdcard"),
        known_restrictions=("coloros_app_clone_paths",),
    ),
    "vivo": ManufacturerProfile(
        key="vivo",
        display_name="Vivo",
        match_names=("vivo",),
        preferred_storage_paths=("/storage/emulated/0", "/sdcard"),
    ),
    "realme": ManufacturerProfile(
        key="realme",
        display_name="Realme",
        match_names=("realme",),
        preferred_storage_paths=("/storage/emulated/0", "/sdcard"),
    ),
    "nothing": ManufacturerProfile(
        key="nothing",
        display_name="Nothing",
        match_names=("nothing",),
        preferred_storage_paths=("/storage/emulated/0", "/sdcard"),
    ),
    "generic": ManufacturerProfile(
        key="generic",
        display_name="Generic Android",
        match_names=(),
        preferred_storage_paths=("/storage/emulated/0", "/sdcard", "/storage/self/primary"),
    ),
}


def resolve_manufacturer_profile(manufacturer: str, brand: str = "") -> ManufacturerProfile:
    haystack = f"{manufacturer} {brand}".lower()
    for profile in MANUFACTURER_PROFILES.values():
        if profile.key == "generic":
            continue
        if any(name in haystack for name in profile.match_names):
            return profile
    return MANUFACTURER_PROFILES["generic"]
