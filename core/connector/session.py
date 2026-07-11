"""Connector session generation and pairing."""

from __future__ import annotations

import uuid
from datetime import datetime

from core.connector.constants import CONNECTOR_EXPORT_ROOT
from core.connector.models import ConnectorSession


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
    """Notify the connector app of the session (best-effort broadcast)."""
    try:
        run_adb(
            [
                "shell",
                "am",
                "broadcast",
                "-a",
                "com.mftpro.forensic.connector.PAIR_SESSION",
                "--es",
                "session_id",
                session.session_id,
                "--es",
                "export_path",
                session.export_path,
            ],
            timeout=15,
        )
        session.paired = True
    except Exception:
        session.paired = False
    return session
