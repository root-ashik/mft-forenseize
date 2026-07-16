"""Pull deleted/trashed files discovered from Forensic Connector exports."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from core.recovery.connector_hints import discover_connector_deleted_paths
from core.recovery.manifest import RecoveryManifest, load_recovery_manifest, write_recovery_manifest
from core.recovery.recovery_engine import make_recovered_record
from core.recovery.recovery_paths import RecoveryLocation


def supplemental_connector_recovery(
    *,
    evidence_root: Path,
    device_root: Path,
    run_adb: Callable[..., str],
    pull_timeout: int,
    evidence_index: List[Dict[str, Any]],
    append_entry: Callable[..., None],
    diagnostic: Callable[..., str],
    log: Optional[Callable[[str, str], None]] = None,
) -> Dict[str, Any]:
    """After connector export, pull any deleted/trashed paths found in connector JSON."""
    _log = log or (lambda _level, _msg: None)
    hints = discover_connector_deleted_paths(evidence_root)
    if not hints:
        return {"status": "skipped", "files_pulled": 0, "reason": "no connector hints"}

    target_root = evidence_root / "recovered_deleted" / "connector_hints"
    target_root.mkdir(parents=True, exist_ok=True)
    connector_location = RecoveryLocation("", "connector_mediastore", "Connector MediaStore")
    manifest_path = evidence_root / "recovered_deleted" / "recovery_manifest.json"
    manifest = load_recovery_manifest(manifest_path) or RecoveryManifest()

    pulled = 0
    for hint in hints:
        remote_path = hint["remote_path"]
        if remote_path.startswith("content://"):
            continue
        safe_name = remote_path.strip("/").replace("/", "__")
        local_file = target_root / safe_name
        local_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            run_adb(["pull", remote_path, str(local_file)], timeout=pull_timeout)
        except Exception as exc:
            diagnostic("INFO", f"Connector supplemental pull skip {remote_path}: {exc}")
            continue
        if not local_file.exists() or local_file.stat().st_size <= 0:
            continue

        recovered_dir = evidence_root / "recovered_connector"
        recovered_dir.mkdir(parents=True, exist_ok=True)
        target_path = recovered_dir / local_file.name
        if target_path.exists():
            target_path.unlink()
        target_path.write_bytes(local_file.read_bytes())

        append_entry(
            target_path,
            "Recovered",
            "recovered_connector",
            remote_path,
            source_path=remote_path,
            recovered=True,
            deleted=True,
            recovery_source="connector_mediastore",
        )
        manifest.add_file(
            make_recovered_record(
                remote_path=remote_path,
                local_path=target_path,
                location=connector_location,
            )
        )
        manifest.locations_scanned.append(remote_path)
        pulled += 1

    if pulled:
        write_recovery_manifest(manifest_path, manifest)
        _log("INFO", f"Connector supplemental deleted recovery: {pulled} file(s)")
    return {"status": "success" if pulled else "partial", "files_pulled": pulled, "hints": len(hints)}
