"""Detect connector left installed after a failed acquisition."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, Optional

from core.connector.lifecycle import is_connector_installed
from core.connector.persistence import load_connector_record, load_workflow_state
from core.debug.resume_info import build_resume_information


def build_connector_crash_information(
    device_root: Path,
    run_adb: Callable[..., str],
) -> Optional[Dict[str, Any]]:
    """Return crash metadata when connector remains after an incomplete acquisition."""
    resume = build_resume_information(device_root)
    if resume is None:
        return None

    record = load_connector_record(device_root)
    if not record.connector_installed or record.install_skipped:
        return resume

    if record.connector_removed:
        return resume

    if not is_connector_installed(run_adb):
        return resume

    workflow = load_workflow_state(device_root)
    if workflow.acquisition_status == "success" and workflow.all_complete():
        return resume

    resume["connector_still_installed"] = True
    resume["connector_message"] = (
        "The previous acquisition did not complete successfully.\n\n"
        "The MFT-Pro Connector is still installed on the device."
    )
    return resume
