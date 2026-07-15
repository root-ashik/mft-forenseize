"""ADB command cache for production acquisition (Phase 8.3).

Caches expensive, read-only device queries so collectors never repeat
identical shell commands during a single acquisition session.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple


@dataclass
class ADBCacheSnapshot:
    """Cached device facts populated during device validation."""

    installed_packages: Set[str] = field(default_factory=set)
    android_version: str = ""
    api_level: str = ""
    root_status: str = "UNKNOWN"
    storage_root: str = ""
    sandbox_restricted: bool = False
    accessible_paths: Dict[str, bool] = field(default_factory=dict)
    packages_loaded: bool = False
    getprop: Dict[str, str] = field(default_factory=dict)
    mount_output: str = ""
    users_output: str = ""
    storage_output: str = ""


class ADBCache:
    """Wrap ``run_adb`` with memoization and sandbox short-circuit."""

    PACKAGE_LIST_KEY = ("shell", "pm", "list", "packages")

    def __init__(self, run_adb: Callable[..., str]) -> None:
        self._run_adb = run_adb
        self._command_cache: Dict[Tuple[Any, ...], str] = {}
        self._failed_paths: Set[str] = set()
        self.snapshot = ADBCacheSnapshot()

    def run(self, command: Any, timeout: Optional[int] = None) -> str:
        key = self._cache_key(command)
        if key in self._command_cache:
            return self._command_cache[key]
        output = self._run_adb(command, timeout=timeout) or ""
        if self._is_cacheable(command):
            self._command_cache[key] = output
        return output

    def mark_path_inaccessible(self, path: str, reason: str = "sandbox_restricted") -> None:
        self._failed_paths.add(path)
        self.snapshot.accessible_paths[path] = False
        if reason == "sandbox_restricted":
            self.snapshot.sandbox_restricted = True

    def is_path_blocked(self, path: str) -> bool:
        if path in self._failed_paths:
            return True
        for blocked in self._failed_paths:
            if path.startswith(blocked.rstrip("/") + "/") or path == blocked:
                return True
        return False

    def load_installed_packages(self, timeout: Optional[int] = None) -> Set[str]:
        if self.snapshot.packages_loaded:
            return self.snapshot.installed_packages
        try:
            output = self.run(["shell", "pm", "list", "packages"], timeout=timeout)
            packages = {
                line.replace("package:", "").strip()
                for line in output.splitlines()
                if line.strip().startswith("package:")
            }
            self.snapshot.installed_packages = packages
            self.snapshot.packages_loaded = True
        except Exception:
            self.snapshot.packages_loaded = True
        return self.snapshot.installed_packages

    def is_package_installed(self, package: str, timeout: Optional[int] = None) -> bool:
        packages = self.load_installed_packages(timeout=timeout)
        return package in packages

    def get_property(self, key: str, timeout: Optional[int] = None) -> str:
        if key in self.snapshot.getprop:
            return self.snapshot.getprop[key]
        try:
            value = (self.run(["shell", "getprop", key], timeout=timeout) or "").strip()
            self.snapshot.getprop[key] = value
            return value
        except Exception:
            self.snapshot.getprop[key] = ""
            return ""

    def load_mount(self, timeout: Optional[int] = None) -> str:
        if self.snapshot.mount_output:
            return self.snapshot.mount_output
        try:
            self.snapshot.mount_output = self.run(["shell", "mount"], timeout=timeout) or ""
        except Exception:
            self.snapshot.mount_output = ""
        return self.snapshot.mount_output

    def load_users(self, timeout: Optional[int] = None) -> str:
        if self.snapshot.users_output:
            return self.snapshot.users_output
        try:
            self.snapshot.users_output = self.run(["shell", "pm", "list", "users"], timeout=timeout) or ""
        except Exception:
            self.snapshot.users_output = ""
        return self.snapshot.users_output

    def load_external_storage(self, timeout: Optional[int] = None) -> str:
        if self.snapshot.storage_output:
            return self.snapshot.storage_output
        try:
            self.snapshot.storage_output = (
                self.run(["shell", "echo", "$EXTERNAL_STORAGE"], timeout=timeout) or ""
            ).strip()
        except Exception:
            self.snapshot.storage_output = ""
        return self.snapshot.storage_output

    def probe_path_once(self, path: str, exists_fn: Callable[[str], bool]) -> bool:
        if path in self.snapshot.accessible_paths:
            return self.snapshot.accessible_paths[path]
        if self.is_path_blocked(path):
            self.snapshot.accessible_paths[path] = False
            return False
        accessible = exists_fn(path)
        self.snapshot.accessible_paths[path] = accessible
        if not accessible and "/data/data" in path:
            self.mark_path_inaccessible("/data/data", "sandbox_restricted")
        return accessible

    @staticmethod
    def _cache_key(command: Any) -> Tuple[Any, ...]:
        if isinstance(command, (list, tuple)):
            return tuple(str(part) for part in command)
        return (str(command),)

    @staticmethod
    def _is_cacheable(command: Any) -> bool:
        if not isinstance(command, (list, tuple)):
            return False
        parts = [str(part) for part in command]
        if parts[:3] == ["shell", "pm", "list"] and "packages" in parts:
            return True
        if parts[:3] == ["shell", "getprop"]:
            return True
        if parts[:3] == ["shell", "echo", "OK"]:
            return True
        if parts[:2] == ["shell", "which"]:
            return True
        if parts[:3] == ["shell", "settings", "get"]:
            return True
        if parts[:2] == ["shell", "mount"]:
            return True
        if parts[:3] == ["shell", "pm", "list"] and "users" in parts:
            return True
        if parts[:3] == ["shell", "echo", "$EXTERNAL_STORAGE"]:
            return True
        return False
