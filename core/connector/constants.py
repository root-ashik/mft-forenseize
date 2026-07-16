"""MFT-Pro Forensic Connector constants."""

from __future__ import annotations

from pathlib import Path

CONNECTOR_PACKAGE = "com.mftpro.forensic.connector"
CONNECTOR_VERSION = "1.0.0"
CONNECTOR_DISPLAY_NAME = "MFT-Pro Forensic Connector"

# Relative to project root; install is skipped gracefully when missing.
CONNECTOR_APK_RELATIVE = Path("assets") / "connector" / "mft-pro-connector.apk"

# On-device export root written by the companion app.
CONNECTOR_EXPORT_ROOT = f"/sdcard/Android/data/{CONNECTOR_PACKAGE}/files/mft_export"

CONNECTOR_STATE_FILENAME = "connector_state.json"

# Artifact categories the connector may export.
CONNECTOR_ARTIFACT_TYPES = (
    "contacts",
    "sms",
    "call_logs",
    "mediastore_metadata",
    "deleted_media_metadata",
    "notification_history",
    "usage_statistics",
    "device_information",
    "application_metadata",
)
