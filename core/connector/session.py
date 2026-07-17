"""Connector session generation and pairing."""

from __future__ import annotations

import time
import uuid
from datetime import datetime
from typing import Callable, Optional

from core.connector.constants import CONNECTOR_EXPORT_ROOT
from core.connector.device_access import read_export_marker
from core.connector.models import ConnectorSession

EXPORT_COMPLETE_FILENAME = "export_complete.json"
EXPORT_POLL_INTERVAL_SECONDS = 1.0
EXPORT_WAIT_TIMEOUT_SECONDS = 75


def generate_session(case_number: str, device_id: str) -> ConnectorSession:
    """Create a unique acquisition session for connector pairing."""
    session_id = f"{case_number}-{device_id}-{uuid.uuid4().hex[:12]}"
    export_path = f"{CONNECTOR_EXPORT_ROOT}/{session_id}"
    return ConnectorSession(
        session_id=session_id,
        case_number=case_number,
        device_id=device_id,
        created_at=datetime.now().isoformat(),
        paired=False,
        export_path=export_path,
    )


def trigger_connector_export(session: ConnectorSession, run_adb, *, log: Optional[Callable[[str, str], None]] = None) -> bool:
    """Launch the connector app and broadcast a pair/export request."""
    _log = log or (lambda level, msg: None)
    try:
        from core.connector.install_workflow import launch_connector_app

        launch_connector_app(run_adb)
    except Exception as exc:
        _log("WARNING", f"Could not launch connector app: {exc}")

    try:
        run_adb(
            [
                "shell",
                "am",
                "start",
                "-n",
                "com.mftpro.forensic.connector/.MainActivity",
                "-a",
                "com.mftpro.forensic.connector.PAIR_SESSION",
                "--es",
                "session_id",
                session.session_id,
                "--es",
                "export_path",
                session.export_path,
                "--es",
                "case_number",
                session.case_number,
                "--es",
                "device_id",
                session.device_id,
            ],
            timeout=20,
        )
    except Exception as exc:
        _log("WARNING", f"Connector activity export trigger failed: {exc}")

    try:
        run_adb(
            [
                "shell",
                "am",
                "broadcast",
                "-a",
                "com.mftpro.forensic.connector.PAIR_SESSION",
                "-n",
                "com.mftpro.forensic.connector/.SessionReceiver",
                "--include-stopped-packages",
                "--receiver-include-background",
                "--es",
                "session_id",
                session.session_id,
                "--es",
                "export_path",
                session.export_path,
                "--es",
                "case_number",
                session.case_number,
                "--es",
                "device_id",
                session.device_id,
            ],
            timeout=20,
        )
        session.paired = True
        return True
    except Exception as exc:
        _log("WARNING", f"Connector pair broadcast failed: {exc}")
        session.paired = False
        return False


def pair_session(session: ConnectorSession, run_adb, *, log: Optional[Callable[[str, str], None]] = None) -> ConnectorSession:
    """Notify the connector app of the session and trigger on-device export."""
    trigger_connector_export(session, run_adb, log=log)
    return session


def wait_for_connector_export(
    run_adb,
    export_path: str,
    *,
    session_id: Optional[str] = None,
    timeout_seconds: int = EXPORT_WAIT_TIMEOUT_SECONDS,
    poll_interval: float = EXPORT_POLL_INTERVAL_SECONDS,
    log: Optional[Callable[[str, str], None]] = None,
    progress_callback: Optional[Callable[[int, str], None]] = None,
    retry_export: Optional[Callable[[], None]] = None,
) -> bool:
    """Poll until the connector writes ``export_complete.json`` or timeout."""
    _log = log or (lambda level, msg: None)
    if session_id is None:
        session_id = export_path.rstrip("/").split("/")[-1]

    start = time.time()
    deadline = start + timeout_seconds
    last_progress_log = 0.0
    retry_at = {15.0, 40.0}
    retried: set[float] = set()

    while time.time() < deadline:
        elapsed = time.time() - start
        remaining = max(0, int(deadline - time.time()))

        if retry_export is not None:
            for mark in retry_at:
                if elapsed >= mark and mark not in retried:
                    retried.add(mark)
                    _log("INFO", f"Connector export not ready after {int(mark)}s — re-triggering on device")
                    retry_export()

        marker_text = read_export_marker(run_adb, session_id)
        if marker_text:
            _log("INFO", f"Connector export complete after {elapsed:.1f}s")
            if progress_callback:
                progress_callback(14, "Connector export complete")
            return True

        if progress_callback:
            percent = 5 + int(min(9, (elapsed / max(timeout_seconds, 1)) * 9))
            progress_callback(percent, f"Waiting for connector export ({remaining}s left)…")

        if elapsed - last_progress_log >= 5:
            last_progress_log = elapsed
            _log("INFO", f"Waiting for connector export ({remaining}s remaining)…")

        time.sleep(poll_interval)

    _log(
        "WARNING",
        "Connector export timed out — continuing with ADB fallback. "
        "Open the connector app on the phone, tap Grant Permissions, then re-run acquisition.",
    )
    if progress_callback:
        progress_callback(14, "Connector export timed out — continuing")
    return False
