"""Read connector export files from the device via run-as and public storage."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Callable, List, Optional

from core.connector.constants import CONNECTOR_EXPORT_ROOT, CONNECTOR_PACKAGE

EXPORT_COMPLETE_FILENAME = "export_complete.json"
CONNECTOR_PUBLIC_EXPORT_ROOT = "/sdcard/Download/mft_pro_connector"


def session_export_relative(session_id: str) -> str:
    return f"files/mft_export/{session_id}"


def export_marker_paths(session_id: str) -> List[str]:
    """Absolute device paths that may contain ``export_complete.json``."""
    session_tail = f"{session_id}/{EXPORT_COMPLETE_FILENAME}"
    return [
        f"{CONNECTOR_EXPORT_ROOT}/{session_tail}",
        f"{CONNECTOR_PUBLIC_EXPORT_ROOT}/{session_tail}",
        f"/storage/emulated/0/Download/mft_pro_connector/{session_tail}",
    ]


def export_relative_marker(session_id: str) -> str:
    return f"{session_export_relative(session_id)}/{EXPORT_COMPLETE_FILENAME}"


def _adb_path_from_run_adb(run_adb: Callable[..., str]) -> Optional[str]:
    try:
        from core.adb_manager import adb_manager

        return adb_manager.adb_path
    except Exception:
        return None


def read_connector_file_via_run_as(
    run_adb: Callable[..., str],
    relative_path: str,
    *,
    timeout: int = 15,
) -> Optional[bytes]:
    """Read a file from the connector app sandbox using ``adb exec-out run-as``."""
    adb_path = _adb_path_from_run_adb(run_adb)
    if not adb_path:
        return None
    try:
        result = subprocess.run(
            [adb_path, "exec-out", "run-as", CONNECTOR_PACKAGE, "cat", relative_path],
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        if result.returncode != 0 or not result.stdout:
            return None
        return result.stdout
    except Exception:
        return None


def read_export_marker(
    run_adb: Callable[..., str],
    session_id: str,
    *,
    timeout: int = 10,
) -> Optional[str]:
    """Return export_complete.json text when the connector finished exporting."""
    relative = export_relative_marker(session_id)
    payload = read_connector_file_via_run_as(run_adb, relative, timeout=timeout)
    if payload:
        text = payload.decode("utf-8", errors="replace").strip()
        if text.startswith("{"):
            return text

    for marker in export_marker_paths(session_id):
        try:
            output = run_adb(["shell", "cat", marker], timeout=timeout) or ""
            text = output.strip()
            if text.startswith("{"):
                return text
        except Exception:
            continue
    return None


def list_connector_export_files(
    run_adb: Callable[..., str],
    session_id: str,
    *,
    timeout: int = 20,
) -> List[str]:
    """List JSON artifact filenames in a connector export session."""
    relative_dir = session_export_relative(session_id)
    adb_path = _adb_path_from_run_adb(run_adb)
    if adb_path:
        try:
            result = subprocess.run(
                [adb_path, "exec-out", "run-as", CONNECTOR_PACKAGE, "ls", relative_dir],
                capture_output=True,
                timeout=timeout,
                check=False,
            )
            if result.returncode == 0 and result.stdout:
                names = result.stdout.decode("utf-8", errors="replace").split()
                return [name for name in names if name.endswith(".json")]
        except Exception:
            pass

    for export_root in (
        f"{CONNECTOR_EXPORT_ROOT}/{session_id}",
        f"{CONNECTOR_PUBLIC_EXPORT_ROOT}/{session_id}",
    ):
        try:
            output = run_adb(["shell", "ls", export_root], timeout=timeout) or ""
            return [part for part in output.split() if part.endswith(".json")]
        except Exception:
            continue
    return []


def pull_connector_file(
    run_adb: Callable[..., str],
    session_id: str,
    filename: str,
    destination: Path,
    *,
    timeout: int = 120,
) -> bool:
    """Pull one connector export file to the investigator workstation."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    relative = f"{session_export_relative(session_id)}/{filename}"
    payload = read_connector_file_via_run_as(run_adb, relative, timeout=timeout)
    if payload:
        destination.write_bytes(payload)
        return destination.exists() and destination.stat().st_size > 0

    for export_root in (
        f"{CONNECTOR_EXPORT_ROOT}/{session_id}",
        f"{CONNECTOR_PUBLIC_EXPORT_ROOT}/{session_id}",
    ):
        remote = f"{export_root}/{filename}"
        try:
            run_adb(["pull", remote, str(destination)], timeout=timeout)
            if destination.exists():
                return True
        except Exception:
            continue
    return False
