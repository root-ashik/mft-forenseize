"""Connector session generation and pairing."""

from __future__ import annotations

import time
import uuid
from datetime import datetime
from pathlib import Path

from core.connector.constants import CONNECTOR_EXPORT_ROOT
from core.connector.models import ConnectorSession

EXPORT_COMPLETE_FILENAME = "export_complete.json"
EXPORT_POLL_INTERVAL_SECONDS = 1.0
EXPORT_WAIT_TIMEOUT_SECONDS = 180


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


def pair_session(session: ConnectorSession, run_adb) -> ConnectorSession:
    """Notify the connector app of the session and trigger on-device export."""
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
            timeout=15,
        )
        session.paired = True
    except Exception:
        session.paired = False
    return session


def wait_for_connector_export(
    run_adb,
    export_path: str,
    *,
    timeout_seconds: int = EXPORT_WAIT_TIMEOUT_SECONDS,
    poll_interval: float = EXPORT_POLL_INTERVAL_SECONDS,
) -> bool:
    """Poll the device until the connector writes ``export_complete.json``."""
    marker = f"{export_path.rstrip('/')}/{EXPORT_COMPLETE_FILENAME}"
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            output = run_adb(["shell", "cat", marker], timeout=10) or ""
            if output.strip().startswith("{"):
                return True
        except Exception:
            pass
        time.sleep(poll_interval)
    return False
