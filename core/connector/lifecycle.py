"""Install and uninstall the MFT-Pro Forensic Connector."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from core.connector.apk_resolver import resolve_connector_apk_path
from core.connector.apk_installer import install_apk_with_fallback
from core.connector.constants import CONNECTOR_PACKAGE, CONNECTOR_VERSION
from core.connector.models import ConnectorLifecycleRecord
from core.connector.persistence import load_connector_record, save_connector_record


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def is_connector_installed(run_adb: Callable[..., str], timeout: int = 15) -> bool:
    try:
        output = run_adb(["shell", "pm", "list", "packages", CONNECTOR_PACKAGE], timeout=timeout) or ""
        return CONNECTOR_PACKAGE in output
    except Exception:
        return False


def get_connector_version(run_adb: Callable[..., str], timeout: int = 15) -> str:
    try:
        output = run_adb(
            ["shell", "dumpsys", "package", CONNECTOR_PACKAGE],
            timeout=timeout,
        ) or ""
        for line in output.splitlines():
            if "versionName=" in line:
                return line.split("versionName=", 1)[1].strip()
    except Exception:
        pass
    return CONNECTOR_VERSION


def install_connector(
    run_adb: Callable[..., str],
    device_root: Path,
    *,
    investigator_choice: str = "install",
    timeout: int = 120,
) -> Dict[str, Any]:
    """Install connector only when investigator explicitly approves. Never auto-install."""
    record = load_connector_record(device_root)
    record.investigator_install_choice = investigator_choice

    if investigator_choice != "install":
        record.install_skipped = True
        save_connector_record(device_root, record)
        return {"status": "skipped", "reason": "investigator chose skip"}

    if is_connector_installed(run_adb, timeout=15):
        record.connector_installed = True
        record.connector_version = get_connector_version(run_adb)
        record.installation_time = record.installation_time or datetime.now().isoformat()
        save_connector_record(device_root, record)
        return {"status": "already_installed", "version": record.connector_version}

    apk_path = resolve_connector_apk_path()
    if apk_path is None:
        record.install_error = (
            "Connector APK not found. Build connector-app or browse to select mft-pro-connector.apk."
        )
        record.install_skipped = True
        save_connector_record(device_root, record)
        return {"status": "error", "error": record.install_error}

    try:
        ok, install_output = install_apk_with_fallback(run_adb, apk_path, timeout=timeout)
        if not ok:
            record.install_error = install_output or "ADB install failed"
            save_connector_record(device_root, record)
            return {"status": "error", "error": record.install_error}
    except Exception as exc:
        record.install_error = str(exc)
        save_connector_record(device_root, record)
        return {"status": "error", "error": str(exc)}

    if not is_connector_installed(run_adb):
        record.install_error = "Install command completed but package not detected"
        save_connector_record(device_root, record)
        return {"status": "error", "error": record.install_error}

    record.connector_installed = True
    record.connector_version = get_connector_version(run_adb)
    record.installation_time = datetime.now().isoformat()
    record.install_skipped = False
    record.install_error = None
    save_connector_record(device_root, record)
    return {"status": "success", "version": record.connector_version}


def uninstall_connector(
    run_adb: Callable[..., str],
    device_root: Path,
    *,
    investigator_choice: str = "uninstall",
    timeout: int = 60,
) -> Dict[str, Any]:
    """Uninstall connector after investigator confirmation."""
    record = load_connector_record(device_root)
    record.investigator_removal_choice = investigator_choice

    if investigator_choice != "uninstall":
        record.connector_removed = False
        save_connector_record(device_root, record)
        return {"status": "kept", "connector_removed": False}

    if not is_connector_installed(run_adb, timeout=15):
        record.connector_removed = True
        record.removal_time = datetime.now().isoformat()
        save_connector_record(device_root, record)
        return {"status": "success", "connector_removed": True, "note": "already absent"}

    try:
        output = run_adb(["uninstall", CONNECTOR_PACKAGE], timeout=timeout) or ""
    except Exception as exc:
        record.uninstall_error = str(exc)
        record.connector_removed = False
        save_connector_record(device_root, record)
        return {"status": "error", "error": str(exc), "connector_removed": False}

    success = "Success" in output or not is_connector_installed(run_adb, timeout=15)
    if success:
        record.connector_removed = True
        record.removal_time = datetime.now().isoformat()
        record.uninstall_error = None
    else:
        record.connector_removed = False
        record.uninstall_error = output.strip() or "uninstall failed"
    save_connector_record(device_root, record)
    return {
        "status": "success" if success else "error",
        "connector_removed": record.connector_removed,
        "error": record.uninstall_error,
    }


def record_skip_install(device_root: Path) -> ConnectorLifecycleRecord:
    record = load_connector_record(device_root)
    record.install_skipped = True
    record.investigator_install_choice = "skip"
    save_connector_record(device_root, record)
    return record
