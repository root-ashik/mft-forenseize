"""Connector APK availability checks (Phase 8.3.1)."""

from __future__ import annotations

from core.connector.apk_resolver import (
    connector_apk_status,
    is_connector_apk_available,
    resolve_connector_apk_path,
    save_connector_apk_path,
    set_session_connector_apk_path,
)

# Backward-compatible alias
connector_apk_path = resolve_connector_apk_path

__all__ = [
    "connector_apk_path",
    "connector_apk_status",
    "is_connector_apk_available",
    "resolve_connector_apk_path",
    "save_connector_apk_path",
    "set_session_connector_apk_path",
]
