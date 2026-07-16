"""Resolve the MFT-Pro Forensic Connector APK path."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Dict, Optional

from core.connector.constants import CONNECTOR_APK_RELATIVE, CONNECTOR_DISPLAY_NAME
from core.utils.adb_config import SETTINGS_PATH

ENV_CONNECTOR_APK = "MFT_PRO_CONNECTOR_APK"
_SESSION_APK_PATH: Optional[Path] = None


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _bundled_apk_path() -> Path:
    return _project_root() / CONNECTOR_APK_RELATIVE


def _read_settings() -> dict:
    if not SETTINGS_PATH.exists():
        return {}
    try:
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def set_session_connector_apk_path(path: Optional[str | Path]) -> None:
    """Override APK path for the current application session (wizard browse)."""
    global _SESSION_APK_PATH
    if not path:
        _SESSION_APK_PATH = None
        return
    candidate = Path(path)
    _SESSION_APK_PATH = candidate if candidate.is_file() else None


def save_connector_apk_path(path: str) -> None:
    """Persist a user-selected connector APK in settings."""
    settings = _read_settings()
    settings["connector_apk_path"] = path
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(settings, indent=2), encoding="utf-8")


def resolve_connector_apk_path() -> Optional[Path]:
    """Return the first valid connector APK path, or None."""
    candidates = []

    if _SESSION_APK_PATH is not None:
        candidates.append(_SESSION_APK_PATH)

    env_path = os.environ.get(ENV_CONNECTOR_APK)
    if env_path:
        candidates.append(Path(env_path))

    settings_path = _read_settings().get("connector_apk_path")
    if settings_path:
        candidates.append(Path(settings_path))

    candidates.append(_bundled_apk_path())

    seen: set[str] = set()
    for path in candidates:
        key = str(path.resolve()) if path.exists() else str(path)
        if key in seen:
            continue
        seen.add(key)
        if path.is_file() and path.stat().st_size > 0:
            return path
    return None


def connector_apk_status() -> Dict[str, object]:
    """Fast local check used before offering Install in the wizard."""
    resolved = resolve_connector_apk_path()
    bundled = _bundled_apk_path()
    available = resolved is not None
    if available:
        message = f"Connector APK is ready ({resolved.name})."
    elif bundled.parent.exists():
        message = (
            f"Connector APK not found at {bundled}.\n\n"
            "Build it with Android Studio (open connector-app/) or run:\n"
            "  .\\scripts\\build_connector_apk.ps1\n\n"
            "Or click Browse APK to select a built connector APK file."
        )
    else:
        message = (
            "Connector APK is not bundled with this MFT-Pro installation. "
            "Use Browse APK to select a connector APK, or continue without the connector."
        )
    return {
        "available": available,
        "path": str(resolved) if resolved else str(bundled),
        "bundled_path": str(bundled),
        "display_name": CONNECTOR_DISPLAY_NAME,
        "message": message,
    }


def is_connector_apk_available() -> bool:
    return resolve_connector_apk_path() is not None
