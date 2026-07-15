"""Storage layout models (Phase 10.1)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

#: Paths that resolve to the same emulated primary storage root on most devices.
EMULATED_STORAGE_ALIASES: Tuple[str, ...] = (
    "/sdcard",
    "/mnt/sdcard",
    "/storage/emulated",
    "/storage/emulated/0",
    "/storage/self",
    "/storage/self/primary",
)


def normalize_storage_root(path: str) -> str:
    """Collapse emulated-storage aliases to a single canonical root."""
    cleaned = (path or "").strip().rstrip("/") or "/"
    if cleaned in EMULATED_STORAGE_ALIASES:
        return "/storage/emulated/0"
    return cleaned


def canonical_path_key(path: str) -> str:
    """Map storage aliases (including nested paths) to a comparable key."""
    cleaned = (path or "").strip().rstrip("/")
    if not cleaned:
        return ""
    if cleaned in EMULATED_STORAGE_ALIASES:
        return "/storage/emulated/0"
    for alias in sorted(EMULATED_STORAGE_ALIASES, key=len, reverse=True):
        prefix = f"{alias}/"
        if cleaned.startswith(prefix):
            suffix = cleaned[len(alias) :]
            return f"/storage/emulated/0{suffix}"
    return cleaned


def dedupe_paths(paths: Sequence[str]) -> List[str]:
    """Deduplicate paths and collapse storage-root permutations."""
    preference = ("/storage/emulated/0", "/storage/self/primary", "/sdcard")
    by_key: Dict[str, str] = {}

    def _prefer(candidate: str, current: str) -> str:
        if candidate in preference and current in preference:
            return candidate if preference.index(candidate) < preference.index(current) else current
        if candidate.startswith("/storage/emulated/0") and not current.startswith("/storage/emulated/0"):
            return candidate
        if current.startswith("/storage/emulated/0") and not candidate.startswith("/storage/emulated/0"):
            return current
        return candidate

    for raw in paths:
        path = (raw or "").strip().rstrip("/")
        if not path:
            continue
        key = canonical_path_key(path)
        current = by_key.get(key)
        if current is None:
            by_key[key] = path
        else:
            by_key[key] = _prefer(path, current)

    ordered: List[str] = []
    seen_keys: set[str] = set()
    for raw in paths:
        path = (raw or "").strip().rstrip("/")
        if not path:
            continue
        key = canonical_path_key(path)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        ordered.append(by_key[key])
    return ordered


@dataclass
class StorageVolume:
    path: str
    label: str = ""
    accessible: bool = False
    volume_type: str = "unknown"  # internal | adopted | removable | emulated
    reason: Optional[str] = None


@dataclass
class StorageLayout:
    primary_root: str = "/storage/emulated/0"
    volumes: List[StorageVolume] = field(default_factory=list)
    media_paths: List[str] = field(default_factory=list)
    user_paths: List[str] = field(default_factory=list)

    def accessible_roots(self) -> List[str]:
        roots = [self.primary_root]
        for volume in self.volumes:
            if volume.accessible and volume.path not in roots:
                roots.append(volume.path)
        return roots

    def unique_accessible_roots(self) -> List[str]:
        """Return one path per physical storage root (no /sdcard duplicates)."""
        by_canonical: Dict[str, str] = {}
        preference = (
            self.primary_root.rstrip("/"),
            "/storage/emulated/0",
            "/storage/self/primary",
            "/sdcard",
        )

        for root in self.accessible_roots():
            cleaned = root.rstrip("/")
            canon = canonical_path_key(cleaned)
            current = by_canonical.get(canon)
            if current is None:
                by_canonical[canon] = cleaned
                continue
            if cleaned in preference and (
                current not in preference or preference.index(cleaned) < preference.index(current)
            ):
                by_canonical[canon] = cleaned

        ordered: List[str] = []
        primary_canon = canonical_path_key(self.primary_root)
        if primary_canon in by_canonical:
            ordered.append(by_canonical.pop(primary_canon))
        ordered.extend(by_canonical.values())
        return ordered

    def standard_folders(self) -> List[str]:
        folders = ("Download", "DCIM", "Pictures", "Movies", "Music", "Documents", "Android/media")
        paths: List[str] = []
        for root in self.unique_accessible_roots():
            for folder in folders:
                paths.append(f"{root.rstrip('/')}/{folder}")
        return paths

    def as_dict(self) -> Dict[str, Any]:
        return {
            "primary_root": self.primary_root,
            "volumes": [
                {
                    "path": v.path,
                    "label": v.label,
                    "accessible": v.accessible,
                    "volume_type": v.volume_type,
                    "reason": v.reason,
                }
                for v in self.volumes
            ],
            "media_paths": list(self.media_paths),
            "user_paths": list(self.user_paths),
            "standard_folders": self.standard_folders(),
        }
