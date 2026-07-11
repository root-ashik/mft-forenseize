"""Non-destructive capability scan (Phase 7.7).

Inventories installed messaging apps, browsers, system artifacts, storage paths,
and permissions without copying files. Output feeds the acquisition wizard and
``capability_report.json``.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Set

from core.acquisition.discovery import discover_storage_root
from core.acquisition.discovery_inventory import build_discovery_inventory
from core.acquisition.investigation_types import resolve_investigation_type
from core.acquisition.shell_utils import (
    FAILURE_MISSING,
    FAILURE_SANDBOX_RESTRICTED,
    classify_adb_failure,
    is_sandbox_path,
    run_shell_find_files,
    run_shell_path_exists,
)
from core.messaging import instagram_config, messenger_config, signal_config, telegram_config, whatsapp_config

#: Sidecar database files probed alongside primary DB paths.
DATABASE_SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")


def _path_exists(run_adb: Callable[..., str], path: str, timeout: int) -> bool:
    return run_shell_path_exists(run_adb, path, timeout)


def _count_files(run_adb: Callable[..., str], path: str, timeout: int) -> int:
    files, _reason = run_shell_find_files(run_adb, path, timeout)
    return len(files)


def _probe_artifact_path(
    run_adb: Callable[..., str],
    path: str,
    timeout: int,
) -> Dict[str, Any]:
    entry: Dict[str, Any] = {
        "path": path,
        "accessible": False,
        "estimated_files": 0,
        "reason_unavailable": None,
    }
    if not _path_exists(run_adb, path, timeout):
        entry["reason_unavailable"] = FAILURE_MISSING
        return entry

    if is_sandbox_path(path):
        entry["reason_unavailable"] = FAILURE_SANDBOX_RESTRICTED
        return entry

    try:
        entry["accessible"] = True
        entry["estimated_files"] = _count_files(run_adb, path, timeout)
        if entry["estimated_files"] == 0:
            entry["reason_unavailable"] = "empty folder"
    except Exception as exc:
        entry["reason_unavailable"] = classify_adb_failure(exc, path)
        entry["accessible"] = False
    return entry


def _installed_packages(run_adb: Callable[..., str], timeout: int) -> Set[str]:
    try:
        output = run_adb(["shell", "pm", "list", "packages"], timeout=timeout) or ""
        packages: Set[str] = set()
        for line in output.splitlines():
            line = line.strip()
            if line.startswith("package:"):
                packages.add(line.split(":", 1)[1])
        return packages
    except Exception:
        return set()


def _scan_messaging_app(
    run_adb: Callable[..., str],
    storage_root: str,
    package_module: Any,
    timeout: int,
) -> Dict[str, Any]:
    installed_packages = _installed_packages(run_adb, timeout)
    packages_report: Dict[str, Any] = {}

    for package in package_module.iter_active_packages():
        if package.package_name not in installed_packages:
            packages_report[package.app_key] = {
                "installed": False,
                "display_name": package.display_name,
                "package_name": package.package_name,
                "reason": "app not installed",
                "targets": {},
            }
            continue

        targets_report: Dict[str, Any] = {}
        for target in package_module.artifact_targets(storage_root, package):
            target_entry: Dict[str, Any] = {
                "label": target.label,
                "available": False,
                "paths": [],
                "estimated_files": 0,
                "reason": None,
            }
            for remote_path in target.remote_paths:
                probe = _probe_artifact_path(run_adb, remote_path, timeout)
                target_entry["paths"].append(probe)
                if probe.get("accessible"):
                    target_entry["available"] = True
                    target_entry["estimated_files"] += int(probe.get("estimated_files") or 0)
                elif target_entry["reason"] is None:
                    target_entry["reason"] = probe.get("reason_unavailable")

            if "database" in target.key.lower():
                sidecars: List[Dict[str, Any]] = []
                for remote_path in target.remote_paths:
                    for name in ("msgstore.db-wal", "msgstore.db-shm", "msgstore.db-journal"):
                        side_path = remote_path if remote_path.endswith(name) else f"{remote_path.rstrip('/')}/{name}"
                        side_probe = _probe_artifact_path(run_adb, side_path, timeout)
                        if side_probe.get("accessible"):
                            sidecars.append({"path": side_path, **side_probe})
                if sidecars:
                    target_entry["sidecars"] = sidecars
                    target_entry["wal_shm"] = True

            targets_report[target.key] = target_entry

        packages_report[package.app_key] = {
            "installed": True,
            "display_name": package.display_name,
            "package_name": package.package_name,
            "targets": targets_report,
        }

    return {
        "installed": any(item.get("installed") for item in packages_report.values()),
        "packages": packages_report,
    }


def _scan_browsers(run_adb: Callable[..., str], storage_root: str, timeout: int) -> Dict[str, Any]:
    browser_packages = (
        "com.android.chrome",
        "com.microsoft.emmx",
        "org.mozilla.firefox",
        "com.brave.browser",
        "com.sec.android.app.sbrowser",
    )
    installed = _installed_packages(run_adb, timeout)
    browsers: Dict[str, Any] = {}
    for pkg in browser_packages:
        if pkg not in installed:
            continue
        data_path = f"/data/data/{pkg}"
        media_path = f"{storage_root.rstrip('/')}/Android/data/{pkg}"
        browsers[pkg] = {
            "installed": True,
            "data_accessible": _path_exists(run_adb, data_path, timeout),
            "media_accessible": _path_exists(run_adb, media_path, timeout),
            "reason_data": "android sandbox" if not _path_exists(run_adb, data_path, timeout) else None,
        }
    return browsers


def run_capability_scan(
    run_adb: Callable[..., str],
    *,
    investigation_type: str = "chat_investigation",
    timeout: int = 30,
    progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Perform a full non-destructive capability scan."""
    investigation = resolve_investigation_type(investigation_type)
    storage_root = discover_storage_root(run_adb, timeout=timeout)

    if progress_callback:
        progress_callback({"phase": "storage", "message": "Scanning storage paths"})

    storage_inventory = build_discovery_inventory(run_adb, storage_root, timeout=timeout)

    if progress_callback:
        progress_callback({"phase": "messaging", "message": "Scanning messaging applications"})

    messaging = {
        "whatsapp": _scan_messaging_app(run_adb, storage_root, whatsapp_config, timeout),
        "telegram": _scan_messaging_app(run_adb, storage_root, telegram_config, timeout),
        "signal": _scan_messaging_app(run_adb, storage_root, signal_config, timeout),
        "messenger": _scan_messaging_app(run_adb, storage_root, messenger_config, timeout),
        "instagram": _scan_messaging_app(run_adb, storage_root, instagram_config, timeout),
    }

    if progress_callback:
        progress_callback({"phase": "browsers", "message": "Scanning browsers"})

    browsers = _scan_browsers(run_adb, storage_root, timeout)

    total_files = int(storage_inventory.get("total_estimated_files") or 0)
    total_bytes = int(storage_inventory.get("total_estimated_bytes") or 0)

    return {
        "investigation_type": investigation.key,
        "investigation_label": investigation.label,
        "planned_stages": list(investigation.stages),
        "storage_root": storage_root,
        "storage_inventory": storage_inventory,
        "messaging": messaging,
        "browsers": browsers,
        "system_artifacts": {"available": True, "reason": None},
        "permissions_summary": {
            "adb_available": True,
            "sandboxed_app_data": True,
            "external_storage_accessible": any(
                entry.get("accessible") for entry in storage_inventory.get("entries", [])
            ),
        },
        "total_estimated_files": total_files,
        "total_estimated_bytes": total_bytes,
    }


def write_capability_report(device_root, report: Dict[str, Any]):
    import json
    from pathlib import Path

    path = Path(device_root) / "capability_report.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return path
