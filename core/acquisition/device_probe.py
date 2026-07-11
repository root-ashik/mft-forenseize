"""Extended device detection for Phase 7.7 acquisition wizard."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, Optional


def probe_device_details(
    run_adb: Callable[..., str],
    *,
    base_info: Optional[Dict[str, str]] = None,
    timeout: int = 15,
) -> Dict[str, Any]:
    """Return extended device fields for the Device Detection wizard page."""
    info: Dict[str, Any] = dict(base_info or {})
    info.setdefault("model", "Unknown")
    info.setdefault("manufacturer", "Unknown")
    info.setdefault("android_version", "Unknown")
    info.setdefault("serial", "Unknown")
    info.setdefault("battery", "Unknown")
    info.setdefault("storage", "Unknown")

    def _query(command, default: str = "Unknown") -> str:
        try:
            output = (run_adb(command, timeout=timeout) or "").strip()
            return output or default
        except Exception:
            return default

    info["api_level"] = _query(["shell", "getprop", "ro.build.version.sdk"])
    info["device_name"] = _query(["shell", "getprop", "ro.product.device"])
    info["build_id"] = _query(["shell", "getprop", "ro.build.id"])

    encryption = _query(["shell", "getprop", "ro.crypto.state"])
    info["encryption"] = encryption if encryption != "Unknown" else _query(["shell", "getprop", "vold.decrypt"])

    adb_enabled = _query(["shell", "settings", "get", "global", "adb_enabled"])
    info["usb_debugging"] = "ENABLED" if adb_enabled == "1" else ("DISABLED" if adb_enabled == "0" else "UNKNOWN")

    root_check = _query(["shell", "which", "su"])
    info["root_status"] = "ROOTED" if root_check and root_check != "Unknown" and "/" in root_check else "NOT ROOTED"

    lock_output = _query(["shell", "dumpsys", "window"], default="")
    lowered = lock_output.lower()
    if "mshowinglockscreen=true" in lowered or "isstatusbarkeyguard=true" in lowered:
        info["screen_lock"] = "LOCKED"
    elif "mshowinglockscreen=false" in lowered:
        info["screen_lock"] = "UNLOCKED"
    else:
        info["screen_lock"] = "UNKNOWN"

    airplane = _query(["shell", "settings", "get", "global", "airplane_mode_on"])
    info["airplane_mode"] = "ON" if airplane == "1" else ("OFF" if airplane == "0" else "UNKNOWN")

    return info
