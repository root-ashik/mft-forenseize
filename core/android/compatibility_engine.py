"""Android compatibility engine (Phase 10.1)."""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Dict, Optional

from core.acquisition.device_probe import probe_device_details
from core.android.android_profile import AndroidProfile
from core.android.manufacturer_profiles import resolve_manufacturer_profile
from core.android.storage_discovery import StorageDiscovery
from core.android.storage_profiles import StorageLayout
from core.android.version_profiles import resolve_version_profile


class CompatibilityEngine:
    """Build AndroidProfile and storage layout for universal acquisition."""

    def __init__(
        self,
        run_adb: Callable[..., str],
        *,
        adb_cache: Any = None,
        timeout: int = 15,
    ) -> None:
        self.run_adb = run_adb
        self.adb_cache = adb_cache
        self.timeout = timeout

    def build(self, base_info: Optional[Dict[str, str]] = None) -> AndroidProfile:
        details = probe_device_details(self.run_adb, base_info=base_info, timeout=self.timeout)
        props = self._load_properties()
        manufacturer = props.get("ro.product.manufacturer") or details.get("manufacturer", "Unknown")
        brand = props.get("ro.product.brand") or manufacturer
        model = props.get("ro.product.model") or details.get("model", "Unknown")
        device = props.get("ro.product.device") or details.get("device_name", "Unknown")
        android_version = props.get("ro.build.version.release") or details.get("android_version", "Unknown")
        sdk_raw = props.get("ro.build.version.sdk") or details.get("api_level") or 0
        try:
            sdk = int(sdk_raw)
        except (TypeError, ValueError):
            sdk = 0
        fingerprint = props.get("ro.build.fingerprint", "Unknown")
        security_patch = props.get("ro.build.version.security_patch", "Unknown")
        abi = props.get("ro.product.cpu.abi", "Unknown")

        mfr_profile = resolve_manufacturer_profile(str(manufacturer), str(brand))
        version_profile = resolve_version_profile(sdk)

        adb_caps = self._probe_adb_capabilities()
        users_info = self._probe_users()

        return AndroidProfile(
            manufacturer=str(manufacturer),
            model=str(model),
            brand=str(brand),
            device=str(device),
            android_version=str(android_version),
            sdk=sdk,
            build_fingerprint=str(fingerprint),
            security_patch=str(security_patch),
            abi=str(abi),
            encryption=str(details.get("encryption", "Unknown")),
            storage_model="scoped" if version_profile.scoped_storage_enforced else "legacy",
            scoped_storage=version_profile.scoped_storage_enforced,
            adb_capabilities=adb_caps,
            root_state=str(details.get("root_status", "NOT ROOTED")),
            work_profile_detected=users_info.get("work_profile", False),
            multiple_users_detected=users_info.get("multiple_users", False),
            serial=str(details.get("serial", "Unknown")),
            battery=str(details.get("battery", "Unknown")),
            usb_debugging=str(details.get("usb_debugging", "UNKNOWN")),
            screen_lock=str(details.get("screen_lock", "UNKNOWN")),
            manufacturer_key=mfr_profile.key,
            version_key=version_profile.key,
        )

    def discover_storage(self, profile: AndroidProfile, *, path_probe: Any = None) -> StorageLayout:
        manufacturer = resolve_manufacturer_profile(profile.manufacturer, profile.brand)
        return StorageDiscovery(
            self.run_adb,
            profile,
            manufacturer,
            timeout=self.timeout,
            path_probe=path_probe,
        ).discover()

    def _run(self, command) -> str:
        if self.adb_cache is not None:
            return self.adb_cache.run(command, timeout=self.timeout)
        return self.run_adb(command, timeout=self.timeout)

    def _load_properties(self) -> Dict[str, str]:
        props: Dict[str, str] = {}
        keys = (
            "ro.product.manufacturer",
            "ro.product.brand",
            "ro.product.model",
            "ro.product.device",
            "ro.build.version.release",
            "ro.build.version.sdk",
            "ro.build.fingerprint",
            "ro.build.version.security_patch",
            "ro.product.cpu.abi",
        )

        def _fetch(key: str) -> tuple[str, str]:
            try:
                value = (self._run(["shell", "getprop", key]) or "").strip()
                return key, value
            except Exception:
                return key, ""

        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(_fetch, key) for key in keys]
            for future in as_completed(futures):
                key, value = future.result()
                if value:
                    props[key] = value
        return props

    def _probe_adb_capabilities(self) -> Dict[str, bool]:
        caps = {"shell": False, "packages": False, "storage": False, "pull": False}

        def _check_shell() -> bool:
            try:
                return (self._run(["shell", "echo", "OK"]) or "").strip() == "OK"
            except Exception:
                return False

        def _check_packages() -> bool:
            try:
                return "package:" in (self._run(["shell", "pm", "list", "packages"]) or "")
            except Exception:
                return False

        def _check_storage() -> bool:
            try:
                return (self._run(["shell", "echo", "$EXTERNAL_STORAGE"]) or "").strip().startswith("/")
            except Exception:
                return False

        def _check_pull() -> bool:
            try:
                return bool((self._run(["shell", "ls", "/sdcard"]) or "").strip())
            except Exception:
                return False

        checks = {
            "shell": _check_shell,
            "packages": _check_packages,
            "storage": _check_storage,
            "pull": _check_pull,
        }
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = {pool.submit(fn): name for name, fn in checks.items()}
            for future in as_completed(futures):
                name = futures[future]
                try:
                    caps[name] = future.result()
                except Exception:
                    caps[name] = False
        return caps

    def _probe_users(self) -> Dict[str, bool]:
        info = {"work_profile": False, "multiple_users": False}
        try:
            output = self._run(["shell", "pm", "list", "users"]) or ""
            users = re.findall(r"UserInfo\{[^:]+:", output)
            info["multiple_users"] = len(users) > 1
            info["work_profile"] = "work" in output.lower() or "managed" in output.lower()
        except Exception:
            pass
        return info
