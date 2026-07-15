"""Android device profile used throughout acquisition (Phase 10.1)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class AndroidProfile:
    """Normalized Android device identity and capability snapshot."""

    manufacturer: str = "Unknown"
    model: str = "Unknown"
    brand: str = "Unknown"
    device: str = "Unknown"
    android_version: str = "Unknown"
    sdk: int = 0
    build_fingerprint: str = "Unknown"
    security_patch: str = "Unknown"
    abi: str = "Unknown"
    encryption: str = "Unknown"
    storage_model: str = "unknown"
    scoped_storage: bool = True
    adb_capabilities: Dict[str, bool] = field(default_factory=dict)
    root_state: str = "NOT ROOTED"
    work_profile_detected: bool = False
    multiple_users_detected: bool = False
    serial: str = "Unknown"
    battery: str = "Unknown"
    usb_debugging: str = "UNKNOWN"
    screen_lock: str = "UNKNOWN"
    manufacturer_key: str = "generic"
    version_key: str = "unknown"

    @property
    def display_name(self) -> str:
        return f"{self.manufacturer} {self.model}".strip()

    def as_dict(self) -> Dict[str, Any]:
        return {
            "manufacturer": self.manufacturer,
            "model": self.model,
            "brand": self.brand,
            "device": self.device,
            "android_version": self.android_version,
            "sdk": self.sdk,
            "build_fingerprint": self.build_fingerprint,
            "security_patch": self.security_patch,
            "abi": self.abi,
            "encryption": self.encryption,
            "storage_model": self.storage_model,
            "scoped_storage": self.scoped_storage,
            "adb_capabilities": dict(self.adb_capabilities),
            "root_state": self.root_state,
            "work_profile_detected": self.work_profile_detected,
            "multiple_users_detected": self.multiple_users_detected,
            "serial": self.serial,
            "battery": self.battery,
            "usb_debugging": self.usb_debugging,
            "screen_lock": self.screen_lock,
            "manufacturer_key": self.manufacturer_key,
            "version_key": self.version_key,
        }

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "AndroidProfile":
        return cls(
            manufacturer=payload.get("manufacturer", "Unknown"),
            model=payload.get("model", "Unknown"),
            brand=payload.get("brand", "Unknown"),
            device=payload.get("device", "Unknown"),
            android_version=payload.get("android_version", "Unknown"),
            sdk=int(payload.get("sdk") or payload.get("api_level") or 0),
            build_fingerprint=payload.get("build_fingerprint", "Unknown"),
            security_patch=payload.get("security_patch", "Unknown"),
            abi=payload.get("abi", "Unknown"),
            encryption=payload.get("encryption", "Unknown"),
            storage_model=payload.get("storage_model", "unknown"),
            scoped_storage=bool(payload.get("scoped_storage", True)),
            adb_capabilities=dict(payload.get("adb_capabilities") or {}),
            root_state=payload.get("root_state", "NOT ROOTED"),
            work_profile_detected=bool(payload.get("work_profile_detected")),
            multiple_users_detected=bool(payload.get("multiple_users_detected")),
            serial=payload.get("serial", "Unknown"),
            battery=payload.get("battery", "Unknown"),
            usb_debugging=payload.get("usb_debugging", "UNKNOWN"),
            screen_lock=payload.get("screen_lock", "UNKNOWN"),
            manufacturer_key=payload.get("manufacturer_key", "generic"),
            version_key=payload.get("version_key", "unknown"),
        )
