"""Parse Chromium Preferences JSON for metadata-only artifacts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple


def _load_preferences(path: str | Path) -> Dict[str, Any]:
    text = Path(path).read_text(encoding="utf-8", errors="ignore")
    return json.loads(text)


def iter_permissions(path: str | Path) -> Iterator[Tuple[str, str, str]]:
    """Yield (permission_type, origin, setting) tuples."""
    try:
        data = _load_preferences(path)
    except (OSError, json.JSONDecodeError):
        return
    content_settings = data.get("profile", {}).get("content_settings", {}).get("exceptions", {})
    for permission_type, origins in content_settings.items():
        if not isinstance(origins, dict):
            continue
        for origin, setting in origins.items():
            yield permission_type, str(origin), json.dumps(setting)[:500]
    notification_settings = data.get("profile", {}).get("content_settings", {}).get("exceptions", {}).get("notifications", {})
    if isinstance(notification_settings, dict):
        for origin, setting in notification_settings.items():
            yield "notifications", str(origin), json.dumps(setting)[:500]


def iter_storage_metadata(path: str | Path) -> Iterator[Tuple[str, str, str]]:
    """Yield (storage_type, origin, name) metadata tuples without values."""
    try:
        data = _load_preferences(path)
    except (OSError, json.JSONDecodeError):
        return
    for origin, entries in (data.get("profile", {}).get("local_storage", {}) or {}).items():
        if isinstance(entries, dict):
            for name in entries.keys():
                yield "local_storage", str(origin), str(name)
    for origin, entries in (data.get("profile", {}).get("session_storage", {}) or {}).items():
        if isinstance(entries, dict):
            for name in entries.keys():
                yield "session_storage", str(origin), str(name)
    for origin, entries in (data.get("profile", {}).get("indexeddb", {}) or {}).items():
        if isinstance(entries, dict):
            for name in entries.keys():
                yield "indexeddb", str(origin), str(name)


def profile_metadata(path: str | Path) -> Dict[str, Any]:
    try:
        data = _load_preferences(path)
    except (OSError, json.JSONDecodeError):
        return {}
    profile = data.get("profile", {})
    return {
        "name": profile.get("name"),
        "created_by_version": profile.get("created_by_version"),
        "is_using_default_name": profile.get("is_using_default_name"),
    }
