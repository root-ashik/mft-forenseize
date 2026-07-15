"""Cached path existence and size probes for acquisition discovery."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Set

from core.acquisition.shell_utils import (
    classify_adb_failure,
    is_sandbox_path,
    run_shell_path_exists,
    shell_du_command,
)
from core.android.storage_profiles import dedupe_paths, normalize_storage_root


class PathProbeCache:
    """Deduplicate and cache path probes so missing paths are never checked twice."""

    def __init__(
        self,
        run_adb: Callable[..., str],
        *,
        adb_cache: Any = None,
        timeout: int = 30,
    ) -> None:
        self._run_adb = run_adb
        self._adb_cache = adb_cache
        self._timeout = timeout
        self._exists_cache: Dict[str, bool] = {}
        self._du_cache: Dict[str, int] = {}
        self._issued_commands: Set[str] = set()

    def dedupe_paths(self, paths: Sequence[str]) -> List[str]:
        """Return unique paths, collapsing storage-root aliases."""
        return dedupe_paths(paths)

    def exists(self, path: str) -> bool:
        """Return whether ``path`` exists, using negative caching."""
        normalized = path.strip()
        if not normalized:
            return False
        if normalized in self._exists_cache:
            return self._exists_cache[normalized]

        if self._adb_cache is not None and self._adb_cache.is_path_blocked(normalized):
            self._exists_cache[normalized] = False
            return False

        if self._adb_cache is not None:
            accessible = self._adb_cache.probe_path_once(normalized, self._probe_exists_uncached)
            self._exists_cache[normalized] = accessible
            return accessible

        accessible = self._probe_exists_uncached(normalized)
        self._exists_cache[normalized] = accessible
        if not accessible and is_sandbox_path(normalized) and self._adb_cache is not None:
            self._adb_cache.mark_path_inaccessible("/data/data", "sandbox_restricted")
        return accessible

    def du_bytes(self, path: str) -> int:
        """Return directory size in bytes; skips ``du`` when existence check fails."""
        normalized = path.strip()
        if not normalized:
            return 0
        if normalized in self._du_cache:
            return self._du_cache[normalized]
        if not self.exists(normalized):
            self._du_cache[normalized] = 0
            return 0

        try:
            self._issued_commands.add(f"du:{normalized}")
            output = (self._run_adb(["shell", shell_du_command(normalized)], timeout=self._timeout) or "").strip()
            if output:
                size = int(output.split()[0]) * 1024
            else:
                size = 0
        except Exception:
            size = 0
        self._du_cache[normalized] = size
        return size

    def probe_entry(self, path: str) -> Dict[str, Any]:
        """Probe a path once and return a discovery-inventory style entry."""
        accessible = self.exists(path)
        entry: Dict[str, Any] = {
            "path": path,
            "accessible": accessible,
            "estimated_files": 0,
            "estimated_bytes": 0,
            "reason_skipped": None,
        }
        if not accessible:
            entry["reason_skipped"] = "sandbox_restricted" if is_sandbox_path(path) else "missing"
            return entry
        entry["estimated_bytes"] = self.du_bytes(path)
        if entry["estimated_bytes"] > 0:
            entry["estimated_files"] = 1
        return entry

    def _probe_exists_uncached(self, path: str) -> bool:
        self._issued_commands.add(f"exists:{path}")
        try:
            return run_shell_path_exists(self._run_adb, path, self._timeout)
        except Exception as exc:
            classify_adb_failure(exc, path)
            return False

    @property
    def negative_paths(self) -> Set[str]:
        return {path for path, exists in self._exists_cache.items() if not exists}
