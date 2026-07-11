"""Artifact catalog for missing-artifact analysis (Phase 7.8).

Maps investigator-facing artifact names to capability target keys and
coverage checks. Values are never hardcoded — status is derived from
capability_report, coverage_report, and evidence at runtime.
"""

from __future__ import annotations

from typing import Any, Dict, List

MESSAGING_APPS: Dict[str, List[Dict[str, str]]] = {
    "whatsapp": [
        {"name": "Live SQLite database", "target": "databases", "coverage": "database", "method": "whatsapp_media"},
        {"name": "WAL", "target": "databases", "sidecar": "wal", "method": "whatsapp_media"},
        {"name": "SHM", "target": "databases", "sidecar": "shm", "method": "whatsapp_media"},
        {"name": "Backup", "target": "backups", "coverage": "media", "method": "whatsapp_media"},
        {"name": "Incremental backup", "target": "backups", "coverage": "media", "method": "whatsapp_media"},
        {"name": "Preferences", "target": "preferences", "coverage": "preferences", "method": "whatsapp_media"},
        {"name": "Logs", "target": "logs", "coverage": "logs", "method": "whatsapp_media"},
        {"name": "Media", "target": "media", "coverage": "media", "method": "whatsapp_media"},
        {"name": "Status", "target": "media", "coverage": "media", "method": "whatsapp_media"},
        {"name": "Profile photos", "target": "media", "coverage": "media", "method": "whatsapp_media"},
    ],
    "telegram": [
        {"name": "Live SQLite database", "target": "databases", "coverage": "database", "method": "telegram_media"},
        {"name": "WAL", "target": "databases", "sidecar": "wal", "method": "telegram_media"},
        {"name": "SHM", "target": "databases", "sidecar": "shm", "method": "telegram_media"},
        {"name": "Cache", "target": "cache", "coverage": "media", "method": "telegram_media"},
        {"name": "Preferences", "target": "preferences", "coverage": "preferences", "method": "telegram_media"},
        {"name": "Logs", "target": "logs", "coverage": "logs", "method": "telegram_media"},
        {"name": "Media", "target": "media", "coverage": "media", "method": "telegram_media"},
        {"name": "Exports", "target": "exports", "coverage": "media", "method": "telegram_media"},
    ],
    "signal": [
        {"name": "Live SQLite database", "target": "databases", "coverage": "database", "method": "signal_media"},
        {"name": "WAL", "target": "databases", "sidecar": "wal", "method": "signal_media"},
        {"name": "SHM", "target": "databases", "sidecar": "shm", "method": "signal_media"},
        {"name": "Attachments", "target": "attachments", "coverage": "media", "method": "signal_media"},
        {"name": "Preferences", "target": "preferences", "coverage": "preferences", "method": "signal_media"},
        {"name": "Logs", "target": "logs", "coverage": "logs", "method": "signal_media"},
        {"name": "Media", "target": "media", "coverage": "media", "method": "signal_media"},
        {"name": "Backups", "target": "backups", "coverage": "media", "method": "signal_media"},
    ],
    "messenger": [
        {"name": "Live SQLite database", "target": "databases", "coverage": "database", "method": "messenger_media"},
        {"name": "WAL", "target": "databases", "sidecar": "wal", "method": "messenger_media"},
        {"name": "SHM", "target": "databases", "sidecar": "shm", "method": "messenger_media"},
        {"name": "Attachments", "target": "attachments", "coverage": "media", "method": "messenger_media"},
        {"name": "Preferences", "target": "preferences", "coverage": "preferences", "method": "messenger_media"},
        {"name": "Logs", "target": "logs", "coverage": "logs", "method": "messenger_media"},
        {"name": "Media", "target": "media", "coverage": "media", "method": "messenger_media"},
        {"name": "Profile", "target": "profile", "coverage": "media", "method": "messenger_media"},
    ],
    "instagram": [
        {"name": "Live SQLite database", "target": "databases", "coverage": "database", "method": "instagram_media"},
        {"name": "WAL", "target": "databases", "sidecar": "wal", "method": "instagram_media"},
        {"name": "SHM", "target": "databases", "sidecar": "shm", "method": "instagram_media"},
        {"name": "Attachments", "target": "attachments", "coverage": "media", "method": "instagram_media"},
        {"name": "Preferences", "target": "preferences", "coverage": "preferences", "method": "instagram_media"},
        {"name": "Logs", "target": "logs", "coverage": "logs", "method": "instagram_media"},
        {"name": "Media", "target": "media", "coverage": "media", "method": "instagram_media"},
        {"name": "Profile", "target": "profile", "coverage": "media", "method": "instagram_media"},
    ],
}

BROWSER_APPS: List[Dict[str, str]] = [
    {"name": "Chrome", "key": "chrome", "method": "browser_artifacts"},
    {"name": "Edge", "key": "edge", "method": "browser_artifacts"},
    {"name": "Brave", "key": "brave", "method": "browser_artifacts"},
    {"name": "Samsung Internet", "key": "samsung_internet", "method": "browser_artifacts"},
    {"name": "Firefox", "key": "firefox", "method": "browser_artifacts"},
]

SYSTEM_ARTIFACTS: List[Dict[str, str]] = [
    {"name": "Installed apps", "key": "applications", "method": "installed_apps"},
    {"name": "Accounts", "key": "accounts", "method": "system_artifacts"},
    {"name": "Wi-Fi", "key": "wifi", "method": "system_artifacts"},
    {"name": "Bluetooth", "key": "bluetooth", "method": "system_artifacts"},
    {"name": "Storage", "key": "storage", "method": "system_artifacts"},
    {"name": "Downloads", "key": "downloads", "method": "downloads"},
    {"name": "Recent documents", "key": "documents", "method": "documents"},
    {"name": "Media", "key": "media_metadata", "method": "media_files"},
    {"name": "SIM", "key": "sim", "method": "system_artifacts"},
]


def _find_target(targets: Dict[str, Any], substr: str) -> Dict[str, Any]:
    for key, target in targets.items():
        if substr in key.lower():
            return target
    return {}


def _recommended_next_step(reason: str, artifact_name: str) -> str:
    reason_lower = (reason or "").lower()
    if "sandbox" in reason_lower or "permission" in reason_lower:
        return "Root Plugin or Forensic Agent (Phase 8)"
    if "backup" in artifact_name.lower() and "encrypt" in reason_lower:
        return "Restore Workspace"
    if "path missing" in reason_lower or "not installed" in reason_lower:
        return "Verify app installation on device"
    if "empty" in reason_lower:
        return "Re-acquire with app in foreground"
    return "Re-run acquisition or select Full Logical profile"
