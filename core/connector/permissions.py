"""Check connector companion app runtime permissions via ADB."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Set

from core.connector.constants import CONNECTOR_PACKAGE

_PERMISSION_LINE_RE = re.compile(
    r"^\s*(android\.permission\.[\w.]+)(?::\s*granted=(true|false))?",
    re.MULTILINE,
)

# Mirror PermissionHelper.RUNTIME in the Android app (API 33+ media set).
_CONNECTOR_RUNTIME_PERMISSIONS_API33 = (
    "android.permission.READ_CONTACTS",
    "android.permission.READ_SMS",
    "android.permission.READ_CALL_LOG",
    "android.permission.READ_PHONE_STATE",
    "android.permission.READ_MEDIA_IMAGES",
    "android.permission.READ_MEDIA_VIDEO",
    "android.permission.READ_MEDIA_AUDIO",
    "android.permission.POST_NOTIFICATIONS",
)

_CONNECTOR_RUNTIME_PERMISSIONS_LEGACY = (
    "android.permission.READ_CONTACTS",
    "android.permission.READ_SMS",
    "android.permission.READ_CALL_LOG",
    "android.permission.READ_PHONE_STATE",
    "android.permission.READ_EXTERNAL_STORAGE",
)

_PERMISSION_LABELS = {
    "android.permission.READ_CONTACTS": "Contacts",
    "android.permission.READ_SMS": "SMS",
    "android.permission.READ_CALL_LOG": "Call logs",
    "android.permission.READ_PHONE_STATE": "Phone state",
    "android.permission.READ_MEDIA_IMAGES": "Photos",
    "android.permission.READ_MEDIA_VIDEO": "Videos",
    "android.permission.READ_MEDIA_AUDIO": "Audio",
    "android.permission.READ_EXTERNAL_STORAGE": "Storage",
    "android.permission.POST_NOTIFICATIONS": "Notifications",
}


def _expected_runtime_permissions(sdk_int: Optional[int]) -> tuple[str, ...]:
    if sdk_int is not None and sdk_int >= 33:
        return _CONNECTOR_RUNTIME_PERMISSIONS_API33
    return _CONNECTOR_RUNTIME_PERMISSIONS_LEGACY


def _parse_granted_permissions(dumpsys_text: str) -> Dict[str, bool]:
    granted: Dict[str, bool] = {}
    in_runtime_block = False
    for line in dumpsys_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("runtime permissions:"):
            in_runtime_block = True
            continue
        if in_runtime_block and stripped.startswith(
            ("install permissions:", "requested permissions:", "User 0:", "Package ["),
        ):
            in_runtime_block = False
        if not in_runtime_block:
            continue
        match = _PERMISSION_LINE_RE.match(line)
        if not match:
            continue
        name, flag = match.group(1), match.group(2)
        granted[name] = flag in (None, "true")
    return granted


def _device_sdk_int(run_adb: Callable[..., str], timeout: int = 10) -> Optional[int]:
    try:
        output = run_adb(["shell", "getprop", "ro.build.version.sdk"], timeout=timeout) or ""
        return int(output.strip())
    except (TypeError, ValueError):
        return None


def check_connector_permissions(
    run_adb: Callable[..., str],
    *,
    timeout: int = 20,
) -> Dict[str, Any]:
    """Return granted/missing connector runtime permissions for the wizard UI."""
    sdk_int = _device_sdk_int(run_adb, timeout=timeout)
    expected = _expected_runtime_permissions(sdk_int)
    try:
        dumpsys = run_adb(["shell", "dumpsys", "package", CONNECTOR_PACKAGE], timeout=timeout) or ""
    except Exception as exc:
        return {
            "status": "error",
            "error": str(exc),
            "all_granted": False,
            "missing": list(expected),
            "missing_labels": [_PERMISSION_LABELS.get(p, p) for p in expected],
        }

    granted_map = _parse_granted_permissions(dumpsys)
    missing: List[str] = []
    granted: List[str] = []
    for permission in expected:
        if granted_map.get(permission):
            granted.append(permission)
        else:
            missing.append(permission)

    missing_labels = [_PERMISSION_LABELS.get(p, p) for p in missing]
    return {
        "status": "ok",
        "all_granted": len(missing) == 0,
        "granted": granted,
        "missing": missing,
        "missing_labels": missing_labels,
        "sdk_int": sdk_int,
    }


def format_connector_permission_status(permission_result: Dict[str, Any]) -> str:
    """Human-readable status line for the acquisition wizard."""
    if permission_result.get("status") == "error":
        return f"Permission check failed: {permission_result.get('error', 'unknown')}"
    if permission_result.get("all_granted"):
        return "Connector permissions: all granted on device."
    labels = permission_result.get("missing_labels") or permission_result.get("missing") or []
    if not labels:
        return "Connector permissions: not verified — tap Grant Permissions on the phone."
    joined = ", ".join(str(label) for label in labels)
    return f"Connector permissions missing on device: {joined}. Tap Grant Permissions on the phone."
