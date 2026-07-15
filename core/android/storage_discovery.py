"""Dynamic Android storage discovery (Phase 10.1)."""

from __future__ import annotations

import re
from typing import Any, Callable, List, Optional, TYPE_CHECKING

from core.android.android_profile import AndroidProfile
from core.android.manufacturer_profiles import ManufacturerProfile
from core.android.storage_profiles import StorageLayout, StorageVolume, dedupe_paths
from core.acquisition.shell_utils import run_shell_path_exists

if TYPE_CHECKING:
    from core.acquisition.path_probe import PathProbeCache


def _probe_path(
    run_adb: Callable[..., str],
    path: str,
    timeout: int,
    *,
    path_probe: Optional["PathProbeCache"] = None,
) -> bool:
    if path_probe is not None:
        return path_probe.exists(path)
    try:
        return run_shell_path_exists(run_adb, path, timeout)
    except Exception:
        return False


def _discover_from_mount(run_adb: Callable[..., str], timeout: int) -> List[StorageVolume]:
    volumes: List[StorageVolume] = []
    try:
        output = run_adb(["shell", "mount"], timeout=timeout) or ""
        for line in output.splitlines():
            if "/storage/" not in line and "emulated" not in line:
                continue
            parts = line.split()
            if not parts:
                continue
            mount_point = parts[2] if len(parts) > 2 else parts[0]
            if mount_point.startswith("/storage/"):
                volume_type = "internal"
                if "emulated" in mount_point:
                    volume_type = "emulated"
                elif re.search(r"/storage/[0-9A-Fa-f-]{8,}", mount_point):
                    volume_type = "adopted"
                elif mount_point not in {"/storage/emulated", "/storage/self"}:
                    volume_type = "removable"
                volumes.append(
                    StorageVolume(path=mount_point, label=mount_point, accessible=True, volume_type=volume_type)
                )
    except Exception:
        pass
    return volumes


def _discover_storage_listing(run_adb: Callable[..., str], timeout: int) -> List[StorageVolume]:
    volumes: List[StorageVolume] = []
    try:
        output = run_adb(["shell", "ls", "/storage"], timeout=timeout) or ""
        for name in output.split():
            name = name.strip()
            if not name or name in {"emulated", "self"}:
                continue
            path = f"/storage/{name}"
            accessible = _probe_path(run_adb, path, timeout)
            volume_type = "emulated" if name.isdigit() else "removable"
            volumes.append(StorageVolume(path=path, label=name, accessible=accessible, volume_type=volume_type))
    except Exception:
        pass
    return volumes


class StorageDiscovery:
    """Discover internal, adopted, and removable storage without fixed assumptions."""

    def __init__(
        self,
        run_adb: Callable[..., str],
        profile: AndroidProfile,
        manufacturer: ManufacturerProfile,
        *,
        timeout: int = 15,
        path_probe: Optional["PathProbeCache"] = None,
    ) -> None:
        self.run_adb = run_adb
        self.profile = profile
        self.manufacturer = manufacturer
        self.timeout = timeout
        self.path_probe = path_probe

    def discover(self) -> StorageLayout:
        primary = self._resolve_primary_root()
        volumes: List[StorageVolume] = []
        probe = self.path_probe

        preferred = dedupe_paths(self.manufacturer.preferred_storage_paths)
        for candidate in preferred:
            if _probe_path(self.run_adb, candidate, self.timeout, path_probe=probe):
                volumes.append(
                    StorageVolume(path=candidate, label="preferred", accessible=True, volume_type="internal")
                )

        volumes.extend(_discover_from_mount(self.run_adb, self.timeout))
        volumes.extend(_discover_storage_listing(self.run_adb, self.timeout))

        deduped: List[StorageVolume] = []
        seen = set()
        for volume in volumes:
            cleaned = volume.path.rstrip("/")
            if cleaned in seen:
                continue
            seen.add(cleaned)
            if not volume.accessible:
                volume.accessible = _probe_path(self.run_adb, volume.path, self.timeout, path_probe=probe)
            if volume.accessible:
                deduped.append(volume)

        layout = StorageLayout(primary_root=primary, volumes=deduped)
        media_candidates = [
            p for p in layout.standard_folders() if "Android/media" in p or _probe_path(
                self.run_adb, p, self.timeout, path_probe=probe
            )
        ]
        layout.media_paths = dedupe_paths(media_candidates)
        return layout

    def _resolve_primary_root(self) -> str:
        probe = self.path_probe
        try:
            output = (self.run_adb(["shell", "echo", "$EXTERNAL_STORAGE"], timeout=self.timeout) or "").strip()
            if output.startswith("/") and _probe_path(self.run_adb, output, self.timeout, path_probe=probe):
                return output
        except Exception:
            pass
        for candidate in dedupe_paths(self.manufacturer.preferred_storage_paths):
            if _probe_path(self.run_adb, candidate, self.timeout, path_probe=probe):
                return candidate
        for volume in _discover_from_mount(self.run_adb, self.timeout):
            if volume.accessible:
                return volume.path
        return (
            self.manufacturer.preferred_storage_paths[0]
            if self.manufacturer.preferred_storage_paths
            else "/storage/emulated/0"
        )
