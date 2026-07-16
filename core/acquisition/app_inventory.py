"""Parse and classify Android package lists for forensic app inventory."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Set


class AppListCategory(str, Enum):
    INSTALLED_USER = "installed_user"
    INSTALLED_SYSTEM = "installed_system"
    DOWNLOADED_REMOVED = "downloaded_removed"
    DISABLED_HIDDEN = "disabled_hidden"
    LAUNCHER_HIDDEN = "launcher_hidden"


_PACKAGE_LINE_RE = re.compile(r"^package:(?P<path>.+?)=(?P<package>[a-zA-Z0-9_.]+)$")
_VERSION_RE = re.compile(r"versionName=([^\s]+)")


@dataclass
class AppInventoryEntry:
    package_name: str
    apk_path: Optional[str] = None
    category: str = AppListCategory.INSTALLED_USER.value
    app_label: Optional[str] = None
    version_name: Optional[str] = None
    installer_package: Optional[str] = None
    hidden: bool = False
    disabled: bool = False
    removed: bool = False
    system_app: bool = False
    launcher_visible: bool = True
    apk_acquired: bool = False
    local_apk_path: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def parse_pm_list_packages_f(text: str) -> Dict[str, str]:
    """Parse ``pm list packages -f`` output into package -> apk path."""
    mapping: Dict[str, str] = {}
    for line in (text or "").splitlines():
        match = _PACKAGE_LINE_RE.match(line.strip())
        if match:
            mapping[match.group("package")] = match.group("path")
    return mapping


def parse_pm_list_packages_plain(text: str) -> Set[str]:
    """Parse ``pm list packages`` (no paths) into package names."""
    packages: Set[str] = set()
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("package:"):
            packages.add(stripped.split(":", 1)[1])
    return packages


def parse_launcher_packages(text: str) -> Set[str]:
    """Parse launcher-visible packages from ``cmd package query-activities`` output."""
    packages: Set[str] = set()
    for line in (text or "").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("No activities"):
            continue
        if "/" in stripped:
            packages.add(stripped.split("/", 1)[0].strip())
        elif stripped.startswith("package:"):
            packages.add(stripped.split(":", 1)[1])
        elif re.match(r"^[a-zA-Z][\w.]+$", stripped):
            packages.add(stripped)
    return packages


def parse_pm_dump_version(text: str) -> Optional[str]:
    match = _VERSION_RE.search(text or "")
    return match.group(1) if match else None


def build_app_inventory(
    *,
    installed_all: Dict[str, str],
    installed_user: Dict[str, str],
    installed_system: Dict[str, str],
    downloaded_removed: Dict[str, str],
    disabled_packages: Set[str],
    launcher_packages: Set[str],
    version_lookup: Optional[Callable[[str], Optional[str]]] = None,
) -> List[AppInventoryEntry]:
    """Merge package list probes into a unified inventory."""
    entries: Dict[str, AppInventoryEntry] = {}

    def _ensure(package: str, apk_path: Optional[str] = None) -> AppInventoryEntry:
        if package not in entries:
            entries[package] = AppInventoryEntry(package_name=package, apk_path=apk_path)
        elif apk_path and not entries[package].apk_path:
            entries[package].apk_path = apk_path
        return entries[package]

    for package, path in installed_all.items():
        entry = _ensure(package, path)
        entry.removed = False

    for package, path in installed_user.items():
        entry = _ensure(package, path)
        entry.category = AppListCategory.INSTALLED_USER.value
        entry.system_app = False

    for package, path in installed_system.items():
        entry = _ensure(package, path)
        entry.category = AppListCategory.INSTALLED_SYSTEM.value
        entry.system_app = True

    for package, path in downloaded_removed.items():
        if package in installed_user or package in installed_system:
            continue
        entry = _ensure(package, path)
        entry.category = AppListCategory.DOWNLOADED_REMOVED.value
        entry.removed = True

    for package in disabled_packages:
        entry = _ensure(package, installed_all.get(package))
        entry.disabled = True
        entry.hidden = True
        if entry.category == AppListCategory.INSTALLED_USER.value:
            entry.category = AppListCategory.DISABLED_HIDDEN.value

    for package, entry in entries.items():
        if entry.removed:
            continue
        if package in launcher_packages:
            entry.launcher_visible = True
        elif not entry.system_app and package in installed_user:
            entry.launcher_visible = False
            entry.hidden = True
            if entry.category == AppListCategory.INSTALLED_USER.value:
                entry.category = AppListCategory.LAUNCHER_HIDDEN.value
        if version_lookup:
            entry.version_name = version_lookup(package)

    return sorted(entries.values(), key=lambda item: (item.category, item.package_name))


def inventory_to_json(entries: Iterable[AppInventoryEntry]) -> str:
    payload = {
        "applications": [entry.to_dict() for entry in entries],
        "summary": summarize_inventory(entries),
    }
    return json.dumps(payload, indent=2)


def load_inventory_from_evidence(evidence_root: Path) -> List[AppInventoryEntry]:
    """Load app inventory from acquired evidence (JSON first, text lists as fallback)."""
    apps_dir = evidence_root / "applications"
    json_path = apps_dir / "applications_inventory.json"
    if json_path.exists():
        payload = json.loads(json_path.read_text(encoding="utf-8"))
        entries = [
            AppInventoryEntry(**{key: value for key, value in row.items() if key in AppInventoryEntry.__dataclass_fields__})
            for row in payload.get("applications", [])
        ]
        if any(not entry.removed for entry in entries):
            return entries

    installed_all = _read_package_file(apps_dir / "packages_all.txt")
    if not installed_all and (apps_dir / "packages.txt").exists():
        installed_all = _read_package_file(apps_dir / "packages.txt")
    if not installed_all:
        return []

    return build_app_inventory(
        installed_all=installed_all,
        installed_user=_read_package_file(apps_dir / "packages_user_installed.txt"),
        installed_system=_read_package_file(apps_dir / "packages_system_installed.txt"),
        downloaded_removed=_read_package_file(apps_dir / "packages_downloaded_removed.txt"),
        disabled_packages=_read_disabled_packages(apps_dir / "packages_disabled_hidden.txt"),
        launcher_packages=set(),
    )


def _read_package_file(path: Path) -> Dict[str, str]:
    if not path.exists():
        return {}
    return parse_pm_list_packages_f(path.read_text(encoding="utf-8"))


def _read_disabled_packages(path: Path) -> Set[str]:
    if not path.exists():
        return set()
    return parse_pm_list_packages_plain(path.read_text(encoding="utf-8"))


def summarize_inventory(entries: Iterable[AppInventoryEntry]) -> Dict[str, int]:
    summary = {
        "total": 0,
        "installed_user": 0,
        "installed_system": 0,
        "downloaded_removed": 0,
        "disabled_hidden": 0,
        "launcher_hidden": 0,
        "apk_acquired": 0,
    }
    for entry in entries:
        summary["total"] += 1
        if entry.category in summary:
            summary[entry.category] += 1
        if entry.apk_acquired:
            summary["apk_acquired"] += 1
    return summary
