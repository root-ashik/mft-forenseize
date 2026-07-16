"""Connector install, launch, and handshake workflow (Phase 8.3.1)."""

from __future__ import annotations

import time
from datetime import datetime
from time import perf_counter
from typing import Any, Callable, Dict, Optional

from core.connector.apk_check import connector_apk_path, is_connector_apk_available
from core.connector.constants import CONNECTOR_PACKAGE
from core.connector.lifecycle import get_connector_version, install_connector, is_connector_installed
from core.connector.session import generate_session, pair_session

HANDSHAKE_TIMEOUT_SECONDS = 30
INSTALL_POLL_INTERVAL = 0.5


def launch_connector_app(run_adb: Callable[..., str], timeout: int = 15) -> Dict[str, Any]:
    """Best-effort launch of the connector companion app."""
    try:
        run_adb(
            [
                "shell",
                "monkey",
                "-p",
                CONNECTOR_PACKAGE,
                "-c",
                "android.intent.category.LAUNCHER",
                "1",
            ],
            timeout=timeout,
        )
        return {"status": "success"}
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


def wait_for_handshake(
    run_adb: Callable[..., str],
    *,
    case_number: str,
    device_id: str,
    timeout_seconds: int = HANDSHAKE_TIMEOUT_SECONDS,
    log: Optional[Callable[[str, str], None]] = None,
) -> Dict[str, Any]:
    """Pair desktop session with connector; poll until paired or timeout."""
    _log = log or (lambda level, msg: None)
    session = generate_session(case_number, device_id)
    start = perf_counter()
    deadline = start + timeout_seconds
    last_error = ""

    while perf_counter() < deadline:
        try:
            paired_session = pair_session(session, run_adb)
            if paired_session.paired:
                elapsed = perf_counter() - start
                _log("INFO", f"Connector handshake completed in {elapsed:.2f}s")
                return {
                    "status": "success",
                    "session_id": paired_session.session_id,
                    "handshake_seconds": round(elapsed, 3),
                    "paired": True,
                }
        except Exception as exc:
            last_error = str(exc)
        time.sleep(INSTALL_POLL_INTERVAL)

    elapsed = perf_counter() - start
    _log("WARNING", f"Connector handshake timed out after {elapsed:.2f}s")
    return {
        "status": "timeout",
        "session_id": session.session_id,
        "handshake_seconds": round(elapsed, 3),
        "paired": False,
        "error": last_error or "handshake timeout",
    }


def run_connector_install_workflow(
    run_adb: Callable[..., str],
    device_root,
    *,
    case_number: str,
    device_id: str,
    log: Optional[Callable[[str, str], None]] = None,
    handshake_timeout: int = HANDSHAKE_TIMEOUT_SECONDS,
) -> Dict[str, Any]:
    """Install APK, confirm on device, launch app, and complete handshake."""
    _log = log or (lambda level, msg: None)
    timings: Dict[str, float] = {}
    workflow_start = perf_counter()

    if not is_connector_apk_available():
        return {
            "status": "error",
            "error": "Connector APK not found. Build connector-app or browse to select mft-pro-connector.apk.",
            "apk_available": False,
            "timings": timings,
        }

    if is_connector_installed(run_adb):
        handshake = wait_for_handshake(
            run_adb,
            case_number=case_number,
            device_id=device_id,
            timeout_seconds=handshake_timeout,
            log=_log,
        )
        timings["handshake_seconds"] = handshake.get("handshake_seconds", 0.0)
        return {
            "status": "already_installed",
            "version": get_connector_version(run_adb),
            "apk_available": True,
            "handshake": handshake,
            "timings": timings,
        }

    install_start = perf_counter()
    install_result = install_connector(run_adb, device_root, investigator_choice="install")
    timings["install_seconds"] = round(perf_counter() - install_start, 3)
    _log("INFO", f"Connector install completed in {timings['install_seconds']}s status={install_result.get('status')}")

    if install_result.get("status") not in {"success", "already_installed"}:
        return {
            **install_result,
            "apk_available": True,
            "timings": timings,
        }

    launch_start = perf_counter()
    launch_result = launch_connector_app(run_adb)
    timings["launch_seconds"] = round(perf_counter() - launch_start, 3)

    handshake = wait_for_handshake(
        run_adb,
        case_number=case_number,
        device_id=device_id,
        timeout_seconds=handshake_timeout,
        log=_log,
    )
    timings["handshake_seconds"] = handshake.get("handshake_seconds", 0.0)
    timings["total_seconds"] = round(perf_counter() - workflow_start, 3)

    if handshake.get("status") == "timeout":
        _log("WARNING", "Connector handshake timed out — investigator may retry or skip")
        return {
            "status": "timeout",
            "error": handshake.get("error", "handshake timeout"),
            "version": install_result.get("version", ""),
            "apk_available": True,
            "handshake": handshake,
            "launch": launch_result,
            "timings": timings,
        }

    return {
        "status": "success",
        "version": install_result.get("version", ""),
        "apk_available": True,
        "handshake": handshake,
        "launch": launch_result,
        "timings": timings,
        "installed_at": datetime.now().isoformat(),
    }
