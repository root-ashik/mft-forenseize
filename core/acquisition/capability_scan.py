"""Non-destructive capability scan (Phase 7.7 / Phase 10.1 lightweight).

The wizard capability scan gathers device identity, installed packages, and
storage roots only. Deep path recursion and acquisition planning are deferred
to the acquisition engine so the scan never blocks the UI or times out.
"""

from __future__ import annotations

import json
from pathlib import Path
from time import perf_counter
from typing import Any, Callable, Dict, List, Optional, Set

from core.acquisition.adb_safety import cap_adb_timeout
from core.acquisition.capability_messaging import build_messaging_capabilities
from core.acquisition.capability_scan_debug import CapabilityScanDebugger, write_capability_scan_debug
from core.acquisition.discovery import discover_storage_root
from core.acquisition.discovery_session import DiscoverySession
from core.acquisition.investigation_types import resolve_investigation_type
from core.acquisition.path_probe import PathProbeCache
from core.acquisition.shell_utils import (
    FAILURE_MISSING,
    FAILURE_SANDBOX_RESTRICTED,
    classify_adb_failure,
    is_sandbox_path,
    run_shell_find_files,
    run_shell_path_exists,
)
from core.acquisition.stage_resolver import resolve_planned_stages
from core.messaging import instagram_config, messenger_config, signal_config, telegram_config, whatsapp_config
from core.utils.logger import get_logger

logger = get_logger(__name__)

#: Sidecar database files probed alongside primary DB paths (deep scan only).
DATABASE_SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")

MESSAGING_MODULES = (
    ("whatsapp", whatsapp_config),
    ("telegram", telegram_config),
    ("signal", signal_config),
    ("messenger", messenger_config),
    ("instagram", instagram_config),
)


def _shallow_storage_inventory(
    path_probe: PathProbeCache,
    storage_root: str,
    storage_roots: List[str],
    timeout: int,
) -> Dict[str, Any]:
    """Probe top-level folders with cached exists + du — no recursive find."""
    entries: List[Dict[str, Any]] = []
    total_files = 0
    total_bytes = 0
    folders = ("Download", "DCIM", "Pictures", "Movies", "Music", "Documents")
    unique_roots = path_probe.dedupe_paths(storage_roots or [storage_root])

    for root in unique_roots:
        root = root.rstrip("/")
        root_entry = {
            "path": root,
            "accessible": path_probe.exists(root),
            "estimated_files": 0,
            "estimated_bytes": 0,
            "reason_skipped": None,
        }
        if root_entry["accessible"]:
            total_files += 1
        entries.append(root_entry)

        for folder in folders:
            path = f"{root}/{folder}"
            entry: Dict[str, Any] = {
                "path": path,
                "accessible": False,
                "estimated_files": 0,
                "estimated_bytes": 0,
                "reason_skipped": FAILURE_MISSING,
            }
            if path_probe.exists(path):
                entry["accessible"] = True
                entry["reason_skipped"] = None
                entry["estimated_bytes"] = path_probe.du_bytes(path)
                if entry["estimated_bytes"] > 0:
                    entry["estimated_files"] = 1
                    total_files += 1
                    total_bytes += entry["estimated_bytes"]
                else:
                    entry["estimated_files"] = 1
                    total_files += 1
            entries.append(entry)

    return {
        "storage_root": storage_root,
        "paths_scanned": len(entries),
        "total_estimated_files": total_files,
        "total_estimated_bytes": total_bytes,
        "entries": entries,
        "scan_mode": "shallow",
    }


def _build_scan_warnings(
    android_profile: Any,
    messaging: Dict[str, Any],
    storage_roots: List[str],
) -> tuple[List[str], List[str]]:
    warnings: List[str] = []
    recommendations: List[str] = []

    if android_profile is not None:
        if android_profile.scoped_storage:
            recommendations.append(
                "Scoped storage active — live app databases are not readable via ADB. "
                "Use local backups, chat exports, or other user-accessible storage."
            )
        if android_profile.root_state != "ROOTED":
            recommendations.append(
                "Non-root acquisition: WhatsApp and similar apps keep chat databases in private storage. "
                "Create a local WhatsApp backup or export chats on the phone before acquisition — root is not required."
            )
        if not android_profile.adb_capabilities.get("packages"):
            warnings.append("Package list unavailable — messaging detection may be incomplete.")

    if not storage_roots:
        warnings.append("No accessible storage roots detected.")

    installed = [key for key, data in messaging.items() if data.get("installed")]
    if not installed:
        warnings.append("No supported messaging applications detected on device.")

    for app_key, app_data in messaging.items():
        packages = app_data.get("packages") or {}
        primary = packages.get(app_key) or next(iter(packages.values()), {})
        if primary.get("installed") and not primary.get("parser_ready"):
            warnings.append(
                f"{primary.get('display_name', app_key)}: parser not ready ({primary.get('parser_ready_reason', 'unknown')})"
            )

    return warnings, recommendations


def _acquisition_coverage(messaging: Dict[str, Any], planned_stages: List[str]) -> float:
    if not planned_stages:
        return 0.0
    installed = sum(1 for key, data in messaging.items() if data.get("installed"))
    messaging_stages = [s for s in planned_stages if s.endswith("_media")]
    if not messaging_stages:
        return 100.0
    covered = sum(
        1
        for stage in messaging_stages
        if _messaging_app_installed_local(messaging, stage.replace("_media", ""))
    )
    return round((covered / len(messaging_stages)) * 100, 1) if messaging_stages else 100.0


def _messaging_app_installed_local(messaging: Dict[str, Any], app_key: str) -> bool:
    return bool((messaging.get(app_key) or {}).get("installed"))


def _format_adb_command(command: Any) -> str:
    if isinstance(command, (list, tuple)):
        return " ".join(str(part) for part in command)
    return str(command)


def _make_timed_adb(
    run_adb: Callable[..., str],
    default_timeout: int,
    debugger: CapabilityScanDebugger,
) -> Callable[..., str]:
    """Wrap ``run_adb`` so every call has a capped timeout and is logged."""

    capped_default = cap_adb_timeout(default_timeout)

    def wrapped(command: Any, timeout: Optional[int] = None) -> str:
        effective = cap_adb_timeout(timeout or capped_default)
        debugger.last_adb_command = _format_adb_command(command)
        return run_adb(command, timeout=effective)

    return wrapped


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
    """Deep artifact probe — used during acquisition, not the wizard scan."""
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


def _installed_browsers(installed_packages: Set[str]) -> List[Dict[str, str]]:
    from core.browser.chromium_config import CHROMIUM_PACKAGES
    from core.browser.firefox_config import FIREFOX_PACKAGES

    browsers: List[Dict[str, str]] = []
    for package in (*CHROMIUM_PACKAGES.values(), *FIREFOX_PACKAGES.values()):
        if not package.active or package.package_name not in installed_packages:
            continue
        browsers.append(
            {
                "package_name": package.package_name,
                "app_key": package.app_key,
                "display_name": package.display_name,
            }
        )
    return browsers


def _adb_available(run_adb: Callable[..., str], timeout: int) -> bool:
    try:
        output = run_adb(["devices"], timeout=timeout) or ""
        return any("\tdevice" in line for line in output.splitlines())
    except Exception:
        return False


def run_capability_scan(
    run_adb: Callable[..., str],
    *,
    investigation_type: str = "chat_investigation",
    timeout: int = 15,
    progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
    device_root: Optional[Path | str] = None,
) -> Dict[str, Any]:
    """Perform a lightweight non-destructive capability scan.

    Gathers Android version, manufacturer, installed packages, and storage roots.
    Returns partial results when individual probes fail instead of aborting.
    """
    investigation = resolve_investigation_type(investigation_type)
    debugger = CapabilityScanDebugger()
    adb = _make_timed_adb(run_adb, timeout, debugger)

    device_details: Dict[str, Any] = {}
    android_profile = None
    storage_layout = None
    storage_root = "/storage/emulated/0"
    storage_roots: List[str] = []
    installed_packages: Set[str] = set()
    path_providers_ready = False
    path_probe: Optional[PathProbeCache] = None

    def _emit(phase: str, message: str, *, fraction: float = 0.0) -> None:
        if progress_callback:
            progress_callback({"phase": phase, "message": message, "fraction": fraction})

    try:
        def _detect_device() -> Dict[str, Any]:
            from core.acquisition.device_probe import probe_device_details

            _emit("device", "Detecting device", fraction=0.05)
            return probe_device_details(adb, timeout=cap_adb_timeout(timeout))

        device_details = debugger.run_step("detect_device", _detect_device, optional=True) or {}

        def _build_discovery_session() -> DiscoverySession:
            _emit("storage", "Discovering storage", fraction=0.15)
            return DiscoverySession.build(
                adb,
                timeout=cap_adb_timeout(timeout),
                base_info=device_details,
            )

        session = debugger.run_step("discovery_session", _build_discovery_session, optional=True)
        if session is not None:
            android_profile = session.android_profile
            storage_layout = session.storage_layout
            storage_root = session.storage_root
            storage_roots = storage_layout.unique_accessible_roots()
            installed_packages = session.installed_packages
            path_probe = session.path_probe
        else:
            storage_root = discover_storage_root(adb, timeout=cap_adb_timeout(timeout))
            storage_roots = [storage_root]
            path_probe = PathProbeCache(adb, timeout=cap_adb_timeout(timeout))
            installed_packages = _installed_packages(adb, cap_adb_timeout(timeout))

        def _init_path_providers() -> bool:
            _emit("paths", "Initializing path providers", fraction=0.25)
            if android_profile is None or storage_layout is None:
                return False
            from core.android.manufacturer_profiles import resolve_manufacturer_profile
            from core.android.path_providers import (
                BrowserPathProvider,
                SignalPathProvider,
                TelegramPathProvider,
                WhatsAppPathProvider,
            )

            manufacturer = resolve_manufacturer_profile(android_profile.manufacturer, android_profile.brand)
            WhatsAppPathProvider(android_profile, storage_layout, manufacturer)
            TelegramPathProvider(android_profile, storage_layout, manufacturer)
            SignalPathProvider(android_profile, storage_layout, manufacturer)
            BrowserPathProvider(android_profile, storage_layout, manufacturer)
            return True

        path_providers_ready = bool(
            debugger.run_step("path_provider_initialization", _init_path_providers, optional=True)
        )

        debugger.skip_step(
            "acquisition_planner",
            "deferred to acquisition engine (disabled during capability scan)",
        )

    except Exception as exc:
        debugger.exception = str(exc)
        logger.error("Capability scan aborted with unhandled error: %s", exc)
        if path_probe is None:
            path_probe = PathProbeCache(adb, timeout=cap_adb_timeout(timeout))

    _emit("finalize", "Finalizing capability report", fraction=0.85)
    storage_inventory = _shallow_storage_inventory(
        path_probe,
        storage_root,
        storage_roots or [storage_root],
        cap_adb_timeout(timeout),
    )

    messaging = build_messaging_capabilities(
        adb,
        installed_packages=installed_packages,
        storage_root=storage_root,
        android_profile=android_profile,
        storage_layout=storage_layout,
        timeout=cap_adb_timeout(timeout),
        modules=MESSAGING_MODULES,
        path_probe=path_probe,
        progress_callback=lambda _key, message: _emit("messaging", message, fraction=0.55),
    )

    browsers = _installed_browsers(installed_packages)

    planned_stages, skipped_stages = resolve_planned_stages(
        investigation.key,
        {"messaging": messaging},
    )
    warnings, recommendations = _build_scan_warnings(android_profile, messaging, storage_roots)
    coverage = _acquisition_coverage(messaging, planned_stages)

    report: Dict[str, Any] = {
        "investigation_type": investigation.key,
        "investigation_label": investigation.label,
        "planned_stages": planned_stages,
        "skipped_stages": skipped_stages,
        "scan_mode": "shallow",
        "storage_root": storage_root,
        "storage_roots": storage_roots or [storage_root],
        "storage_inventory": storage_inventory,
        "device_details": device_details,
        "android_profile": android_profile.as_dict() if android_profile is not None else None,
        "storage_layout": storage_layout.as_dict() if storage_layout is not None else None,
        "installed_package_count": len(installed_packages),
        "path_providers_ready": path_providers_ready,
        "messaging": messaging,
        "browsers": {"installed": browsers, "count": len(browsers)},
        "system_artifacts": {"scan_deferred": True},
        "permissions_summary": {
            "adb_available": _adb_available(adb, cap_adb_timeout(timeout)),
            "sandboxed_app_data": True,
            "external_storage_accessible": bool(storage_roots),
        },
        "total_estimated_files": int(storage_inventory.get("total_estimated_files") or 0),
        "total_estimated_bytes": int(storage_inventory.get("total_estimated_bytes") or 0),
        "acquisition_coverage_percent": coverage,
        "warnings": warnings,
        "recommendations": recommendations,
        "capability_scan_debug": debugger.snapshot(),
    }

    if device_root is not None:
        write_capability_scan_debug(device_root, report["capability_scan_debug"])

    return report


def write_capability_report(device_root: Path | str, report: Dict[str, Any]) -> Path:
    path = Path(device_root) / "capability_report.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return path
