"""Resolve human-readable application labels from acquired evidence."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, Optional

from core.applications.app_classifier import humanize_package_name
from core.applications.known_apps import known_app

_PACKAGE_HEADER_RE = re.compile(r"^\s*Package\s+\[([\w\.\-]+)\]")
_LABEL_PATTERNS = (
    re.compile(r"application-label(?:-loc)?='([^']+)'"),
    re.compile(r'application-label(?:-loc)?="([^"]+)"'),
    re.compile(r"application-label(?:-loc)?=([^\s,]+)"),
    re.compile(r"nonLocalizedLabel=([^\s,]+)"),
    re.compile(r"\blabel=([^\s,]+)"),
)


def parse_dumpsys_labels(text: str) -> Dict[str, str]:
    """Extract package labels from ``dumpsys package packages`` output."""
    labels: Dict[str, str] = {}
    if not text:
        return labels

    current_package: Optional[str] = None
    for line in text.splitlines():
        header_match = _PACKAGE_HEADER_RE.match(line)
        if header_match:
            current_package = header_match.group(1)
            continue
        if not current_package:
            continue
        for pattern in _LABEL_PATTERNS:
            match = pattern.search(line)
            if not match:
                continue
            label = match.group(1).strip()
            if label and not label.startswith("0x"):
                labels[current_package] = label
                break
    return labels


def load_label_sources(evidence_root: Path) -> Dict[str, str]:
    """Merge labels from dumpsys, inventory JSON, and known packages."""
    labels: Dict[str, str] = {}

    packages_dump = evidence_root / "system_metadata" / "packages.txt"
    if packages_dump.exists():
        labels.update(parse_dumpsys_labels(packages_dump.read_text(encoding="utf-8", errors="replace")))

    inventory_path = evidence_root / "applications" / "applications_inventory.json"
    if inventory_path.exists():
        payload = json.loads(inventory_path.read_text(encoding="utf-8"))
        for row in payload.get("applications", []):
            package = row.get("package_name")
            app_label = row.get("app_label")
            if package and app_label:
                labels[package] = app_label

    cache_path = evidence_root / "applications" / "labels_cache.json"
    if cache_path.exists():
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        labels.update(cached.get("labels", {}))

    return labels


def resolve_app_label(
    package_name: str,
    *,
    label_lookup: Optional[Dict[str, str]] = None,
    inventory_label: Optional[str] = None,
) -> str:
    """Return the best available display name for a package."""
    if inventory_label:
        return inventory_label
    if label_lookup and label_lookup.get(package_name):
        return label_lookup[package_name]
    known = known_app(package_name)
    if known:
        return known[0]
    return humanize_package_name(package_name)
