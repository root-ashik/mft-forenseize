"""Connector APK availability checks (Phase 8.3.1)."""

from __future__ import annotations

from pathlib import Path
from typing import Dict

from core.connector.constants import CONNECTOR_APK_RELATIVE, CONNECTOR_DISPLAY_NAME


def connector_apk_path() -> Path:
    return Path(__file__).resolve().parents[2] / CONNECTOR_APK_RELATIVE


def is_connector_apk_available() -> bool:
    """Return True when the bundled connector APK is present on disk."""
    path = connector_apk_path()
    return path.is_file() and path.stat().st_size > 0


def connector_apk_status() -> Dict[str, object]:
    """Fast local check used before offering Install in the wizard."""
    path = connector_apk_path()
    available = is_connector_apk_available()
    return {
        "available": available,
        "path": str(path),
        "display_name": CONNECTOR_DISPLAY_NAME,
        "message": (
            "Connector APK is ready."
            if available
            else "Connector APK is not bundled with this MFT-Pro installation. "
            "You can continue acquisition without the connector."
        ),
    }
