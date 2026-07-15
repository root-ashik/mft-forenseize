"""Single-session discovery context built once per acquisition run."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Set

from core.acquisition.path_probe import PathProbeCache
from core.android.android_profile import AndroidProfile
from core.android.compatibility_engine import CompatibilityEngine
from core.android.storage_profiles import StorageLayout


@dataclass
class DiscoverySession:
    """Shared discovery state: profile, storage, packages, and path probes."""

    android_profile: AndroidProfile
    storage_layout: StorageLayout
    installed_packages: Set[str]
    path_probe: PathProbeCache
    compat_engine: CompatibilityEngine
    storage_root: str

    @classmethod
    def build(
        cls,
        run_adb: Callable[..., str],
        *,
        adb_cache: Any = None,
        timeout: int = 30,
        base_info: Optional[Dict[str, Any]] = None,
    ) -> "DiscoverySession":
        compat = CompatibilityEngine(run_adb, adb_cache=adb_cache, timeout=timeout)
        path_probe = PathProbeCache(run_adb, adb_cache=adb_cache, timeout=timeout)
        profile = compat.build(base_info=base_info)
        layout = compat.discover_storage(profile, path_probe=path_probe)

        if adb_cache is not None:
            installed = adb_cache.load_installed_packages(timeout=timeout)
            adb_cache.snapshot.storage_root = layout.primary_root
            adb_cache.snapshot.android_version = profile.android_version
            adb_cache.snapshot.api_level = str(profile.sdk)
            adb_cache.snapshot.root_status = profile.root_state
        else:
            installed = _load_installed_packages(run_adb, timeout)

        return cls(
            android_profile=profile,
            storage_layout=layout,
            installed_packages=installed,
            path_probe=path_probe,
            compat_engine=compat,
            storage_root=layout.primary_root,
        )


def _load_installed_packages(run_adb: Callable[..., str], timeout: int) -> Set[str]:
    try:
        output = run_adb(["shell", "pm", "list", "packages"], timeout=timeout) or ""
        return {
            line.replace("package:", "").strip()
            for line in output.splitlines()
            if line.strip().startswith("package:")
        }
    except Exception:
        return set()
