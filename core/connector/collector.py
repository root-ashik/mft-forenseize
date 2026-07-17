"""Collect artifacts exported by the MFT-Pro Forensic Connector."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from core.acquisition.shell_utils import run_shell_find_files, run_shell_path_exists
from core.connector.constants import CONNECTOR_ARTIFACT_TYPES, CONNECTOR_PACKAGE
from core.connector.lifecycle import is_connector_installed
from core.connector.models import ConnectorLifecycleRecord, ConnectorSession
from core.connector.persistence import load_connector_record, save_connector_record
from core.connector.device_access import list_connector_export_files, pull_connector_file
from core.connector.session import EXPORT_WAIT_TIMEOUT_SECONDS, pair_session, wait_for_connector_export
from core.device.adb_content_parser import parse_content_query_rows
from core.evidence.classifier import EvidenceClassifier
from core.hashing.engine import hash_file_dual


def _pull_file(run_adb: Callable[..., str], remote: str, local: Path, timeout: int) -> bool:
    try:
        local.parent.mkdir(parents=True, exist_ok=True)
        run_adb(["pull", remote, str(local)], timeout=timeout)
        return local.exists() and local.stat().st_size >= 0
    except Exception:
        return False


def _adb_fallback_collect(run_adb: Callable[..., str], timeout: int) -> Dict[str, Any]:
    """Best-effort direct ADB collection when connector export is empty."""
    artifacts: Dict[str, Any] = {}
    queries = {
        "contacts": "content://com.android.contacts/contacts",
        "sms": "content://sms/",
        "call_logs": "content://call_log/calls",
    }
    for artifact_type, uri in queries.items():
        try:
            raw = run_adb(["shell", "content", "query", "--uri", uri], timeout=timeout) or ""
            rows = parse_content_query_rows(raw)
            artifacts[artifact_type] = {
                "status": "partial" if rows else "empty",
                "rows": rows,
                "raw_bytes": len(raw.encode("utf-8")),
            }
        except Exception as exc:
            artifacts[artifact_type] = {"status": "error", "error": str(exc), "rows": []}
    return artifacts


class ConnectorCollector:
    """Pull connector session export and register evidence entries."""

    def __init__(
        self,
        *,
        run_adb: Callable[..., str],
        device_root: Path,
        evidence_root: Path,
        evidence_index: List[Dict[str, Any]],
        case_number: str,
        device_id: str,
        log: Optional[Callable[[str, str], None]] = None,
        register_evidence: Optional[Callable[[Dict[str, Any]], Any]] = None,
        progress_callback: Optional[Callable[[int, str], None]] = None,
        pull_timeout: int = 120,
        discovery_timeout: int = 30,
    ) -> None:
        self.run_adb = run_adb
        self.device_root = device_root
        self.evidence_root = evidence_root
        self.evidence_index = evidence_index
        self.case_number = case_number
        self.device_id = device_id
        self.log = log or (lambda level, msg: None)
        self.register_evidence = register_evidence
        self.progress_callback = progress_callback
        self.pull_timeout = pull_timeout
        self.discovery_timeout = discovery_timeout
        self.staging_root = evidence_root / "connector_exports"

    def collect(self, session: ConnectorSession) -> Dict[str, Any]:
        record = load_connector_record(self.device_root)
        record.collection_start = datetime.now().isoformat()
        record.session_id = session.session_id
        save_connector_record(self.device_root, record)

        if not is_connector_installed(self.run_adb):
            record.collection_end = datetime.now().isoformat()
            save_connector_record(self.device_root, record)
            return {"status": "skipped", "reason": "connector not installed"}

        pair_session(session, self.run_adb, log=self.log)
        self.log("INFO", f"Connector session {session.session_id} paired")

        export_path = session.export_path

        def _retry_export() -> None:
            pair_session(session, self.run_adb, log=self.log)

        self.log("INFO", f"Waiting for connector export (max {EXPORT_WAIT_TIMEOUT_SECONDS}s)...")
        export_ready = wait_for_connector_export(
            self.run_adb,
            export_path,
            session_id=session.session_id,
            timeout_seconds=EXPORT_WAIT_TIMEOUT_SECONDS,
            log=self.log,
            progress_callback=self.progress_callback,
            retry_export=_retry_export,
        )
        if export_ready:
            self.log("INFO", "Connector export complete marker detected")
        else:
            self.log("WARNING", "Connector export marker not detected — pulling any available files")

        files: List[str] = []
        discovered_names = list_connector_export_files(self.run_adb, session.session_id, timeout=self.discovery_timeout)
        if discovered_names:
            files = discovered_names
        elif run_shell_path_exists(self.run_adb, export_path, self.discovery_timeout):
            files, _reason = run_shell_find_files(self.run_adb, export_path, self.discovery_timeout)

        pulled_files: List[Dict[str, Any]] = []
        artifacts_collected: List[str] = []

        if files:
            for filename in files:
                local_file = self.staging_root / session.session_id / Path(filename).name
                pulled = pull_connector_file(
                    self.run_adb,
                    session.session_id,
                    Path(filename).name,
                    local_file,
                    timeout=self.pull_timeout,
                )
                if not pulled:
                    remote_file = f"{export_path.rstrip('/')}/{Path(filename).name}"
                    pulled = _pull_file(self.run_adb, remote_file, local_file, self.pull_timeout)
                if not pulled or not local_file.exists():
                    continue
                relative = local_file.name
                entry = self._register_local_file(local_file, f"connector://{session.session_id}/{relative}")
                if entry:
                    pulled_files.append(entry)
                    artifact_type = self._infer_artifact_type(relative)
                    if artifact_type:
                        artifacts_collected.append(artifact_type)
                    self._stage_pulled_connector_file(local_file, relative)
        else:
            self.log("INFO", "Connector export empty — attempting ADB fallback collection")
            fallback = _adb_fallback_collect(self.run_adb, self.discovery_timeout)
            payload_map = {
                "contacts": ("contacts.json", "contacts"),
                "sms": ("sms.json", "messages"),
                "call_logs": ("call_logs.json", "calls"),
            }
            for artifact_type, info in fallback.items():
                rows = info.get("rows") or []
                filename, key = payload_map.get(artifact_type, (f"{artifact_type}.json", artifact_type))
                local_file = self.staging_root / session.session_id / filename
                local_file.parent.mkdir(parents=True, exist_ok=True)
                payload: Dict[str, Any] = {
                    key: rows,
                    "count": len(rows),
                    "source": "adb_fallback",
                }
                if info.get("status") == "error":
                    payload["error"] = info.get("error")
                elif not rows:
                    payload["error"] = "empty_or_permission_denied"
                local_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
                entry = self._register_local_file(local_file, f"connector://{artifact_type}")
                if entry:
                    pulled_files.append(entry)
                    if rows:
                        artifacts_collected.append(artifact_type)
                    self._mirror_connector_artifact(local_file, artifact_type)

        manifest_path = self.staging_root / session.session_id / "connector_manifest.json"
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest = {
            "session_id": session.session_id,
            "export_path": export_path,
            "files_pulled": len(pulled_files),
            "artifacts": artifacts_collected,
            "package": CONNECTOR_PACKAGE,
        }
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        self._register_local_file(manifest_path, f"connector://manifest/{session.session_id}")

        record.collection_end = datetime.now().isoformat()
        record.artifacts_collected = artifacts_collected
        save_connector_record(self.device_root, record)

        status = "success" if pulled_files else "partial"
        return {
            "status": status,
            "session_id": session.session_id,
            "files_pulled": len(pulled_files),
            "artifacts": artifacts_collected,
            "pulled_files": pulled_files,
            "manifest_path": str(manifest_path),
        }

    def _mirror_connector_artifact(self, local_file: Path, artifact_type: str) -> None:
        """Copy connector JSON artifacts into standard evidence folders for loaders."""
        if artifact_type == "call_logs":
            target_dir = self.evidence_root / "call_logs"
            target_dir.mkdir(parents=True, exist_ok=True)
            target = target_dir / "call_logs.json"
            try:
                target.write_text(local_file.read_text(encoding="utf-8"), encoding="utf-8")
                self._register_local_file(target, "connector://call_logs/mirror")
            except Exception:
                pass

    def _stage_pulled_connector_file(self, local_file: Path, remote_name: str) -> None:
        """Stage browser History databases from connector export into parser search paths."""
        lower = remote_name.lower().replace("\\", "/")
        if local_file.name == "History" or lower.endswith("/history"):
            parts = lower.split("/")
            app_key = "chrome"
            if "browser" in parts:
                idx = parts.index("browser")
                if idx + 1 < len(parts):
                    app_key = parts[idx + 1]
            elif "samsung" in lower:
                app_key = "samsung_internet"
            elif "edge" in lower or "emmx" in lower:
                app_key = "edge"
            elif "brave" in lower:
                app_key = "brave"
            target_dir = self.evidence_root / f"{app_key}_databases" / "connector_export"
            target_dir.mkdir(parents=True, exist_ok=True)
            target = target_dir / "History"
            try:
                target.write_bytes(local_file.read_bytes())
                self._register_local_file(target, f"connector://browser/{app_key}/History")
            except Exception:
                pass
        elif local_file.name == "call_logs.json":
            self._mirror_connector_artifact(local_file, "call_logs")

    def _infer_artifact_type(self, filename: str) -> Optional[str]:
        lower = filename.lower()
        for artifact in CONNECTOR_ARTIFACT_TYPES:
            if artifact.replace("_", "") in lower.replace("_", "").replace("-", ""):
                return artifact
        if "contact" in lower:
            return "contacts"
        if "sms" in lower:
            return "sms"
        if "call" in lower:
            return "call_logs"
        return "application_metadata"

    def _register_local_file(self, local_file: Path, source_path: str) -> Optional[Dict[str, Any]]:
        if not local_file.exists():
            return None
        sha256, md5 = hash_file_dual(local_file)
        category, subcategory = EvidenceClassifier.classify_artifact("connector", local_file)
        relative = local_file.relative_to(self.device_root).as_posix()
        entry = {
            "path": relative,
            "filename": local_file.name,
            "size": local_file.stat().st_size,
            "hash": sha256,
            "sha256": sha256,
            "md5": md5,
            "category": category,
            "subcategory": subcategory,
            "source": "connector",
            "source_path": source_path,
            "collector": "connector",
            "acquisition_source": "connector",
        }
        self.evidence_index.append(entry)
        if self.register_evidence:
            try:
                registered = self.register_evidence(entry)
                if registered and registered.get("evidence_id"):
                    entry["evidence_id"] = registered["evidence_id"]
            except Exception:
                pass
        return entry
