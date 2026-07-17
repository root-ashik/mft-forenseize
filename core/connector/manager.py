"""Connector lifecycle orchestrator."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from core.connector.apk_check import connector_apk_status
from core.connector.collector import ConnectorCollector
from core.connector.install_workflow import launch_connector_app, run_connector_install_workflow
from core.connector.lifecycle import (
    is_connector_installed,
    record_skip_install,
    uninstall_connector,
)
from core.connector.merge import merge_connector_evidence
from core.connector.models import ConnectorLifecycleRecord
from core.connector.persistence import load_connector_record, save_connector_record
from core.connector.permissions import check_connector_permissions
from core.connector.session import generate_session
from core.connector.verification import can_uninstall_connector, mark_workflow_partial, update_workflow_from_engine_result, verify_connector_export


class ConnectorLifecycleManager:
    """Manages install, session, collection, merge, and safe uninstall."""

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
    ) -> None:
        self.run_adb = run_adb
        self.device_root = Path(device_root)
        self.evidence_root = Path(evidence_root)
        self.evidence_index = evidence_index
        self.case_number = case_number
        self.device_id = device_id
        self.log = log or (lambda level, msg: None)
        self.register_evidence = register_evidence
        self._session = None

    def is_installed(self) -> bool:
        return is_connector_installed(self.run_adb)

    def record(self) -> ConnectorLifecycleRecord:
        return load_connector_record(self.device_root)

    def check_apk(self) -> Dict[str, Any]:
        return connector_apk_status()

    def prepare_install(self, investigator_choice: str) -> Dict[str, Any]:
        """Handle explicit Install or Skip — never auto-install."""
        if investigator_choice == "skip":
            record_skip_install(self.device_root)
            self.log("INFO", "Investigator skipped connector installation")
            return {"status": "skipped", "choice": "skip"}

        return run_connector_install_workflow(
            self.run_adb,
            self.device_root,
            case_number=self.case_number,
            device_id=self.device_id,
            log=self.log,
        )

    def create_session(self):
        self._session = generate_session(self.case_number, self.device_id)
        record = load_connector_record(self.device_root)
        record.session_id = self._session.session_id
        save_connector_record(self.device_root, record)
        return self._session

    def collect_and_merge(self, *, progress_callback: Optional[Callable[[int, str], None]] = None) -> Dict[str, Any]:
        """Run connector acquisition and merge into case evidence."""
        record = load_connector_record(self.device_root)
        if record.install_skipped and not record.connector_installed:
            return {"status": "skipped", "reason": "connector not installed"}

        if not is_connector_installed(self.run_adb):
            return {"status": "skipped", "reason": "connector not on device"}

        permission_result = check_connector_permissions(self.run_adb)
        if not permission_result.get("all_granted"):
            missing = ", ".join(permission_result.get("missing_labels") or [])
            self.log(
                "WARNING",
                f"Connector permissions missing ({missing}). "
                "Open the connector app on the phone and tap Grant Permissions.",
            )
            launch_connector_app(self.run_adb)

        session = self._session or self.create_session()
        collector = ConnectorCollector(
            run_adb=self.run_adb,
            device_root=self.device_root,
            evidence_root=self.evidence_root,
            evidence_index=self.evidence_index,
            case_number=self.case_number,
            device_id=self.device_id,
            log=self.log,
            register_evidence=self.register_evidence,
            progress_callback=progress_callback,
        )
        collect_result = collector.collect(session)
        verification = verify_connector_export(collect_result)
        merge_result = merge_connector_evidence(collect_result, self.evidence_index)
        supplemental = self._supplemental_deleted_recovery()
        self.log(
            "INFO",
            f"Connector export verification: {verification.get('status')} "
            f"files={verification.get('file_count', 0)}",
        )
        return {
            "status": collect_result.get("status", "partial"),
            "collection": collect_result,
            "merge": merge_result,
            "verification": verification,
            "permissions": permission_result,
            "supplemental_deleted_recovery": supplemental,
        }

    def _supplemental_deleted_recovery(self) -> Dict[str, Any]:
        """Pull deleted/trashed paths referenced in connector MediaStore exports."""
        from core.hashing.engine import hash_file_dual
        from core.recovery.connector_recovery import supplemental_connector_recovery

        def _append_entry(
            path: Path,
            category: str,
            subcategory: str,
            source: str,
            *,
            source_path: Optional[str] = None,
            recovered: bool = False,
            deleted: bool = False,
            recovery_source: Optional[str] = None,
        ) -> None:
            if not path.exists():
                return
            sha256, md5, _size = hash_file_dual(path)
            relative = path.relative_to(self.device_root).as_posix()
            entry = {
                "category": category,
                "subcategory": subcategory,
                "path": relative,
                "size": path.stat().st_size,
                "hash": sha256,
                "sha256": sha256,
                "md5": md5,
                "source": source,
                "source_path": source_path or source,
                "collector": "deleted_file_recovery",
                "recovered_flag": 1 if recovered else 0,
                "deleted_flag": 1 if deleted else 0,
                "recovery_source": recovery_source,
            }
            self.evidence_index.append(entry)
            if self.register_evidence:
                try:
                    self.register_evidence(entry)
                except Exception:
                    pass

        return supplemental_connector_recovery(
            evidence_root=self.evidence_root,
            device_root=self.device_root,
            run_adb=self.run_adb,
            pull_timeout=120,
            evidence_index=self.evidence_index,
            append_entry=_append_entry,
            diagnostic=lambda level, msg: self.log(level, msg),
            log=self.log,
        )

    def finalize_workflow(self, engine_result: Dict[str, Any], acquisition_status: str) -> None:
        if acquisition_status == "success":
            update_workflow_from_engine_result(
                self.device_root,
                engine_result,
                acquisition_status=acquisition_status,
                evidence_count=len(self.evidence_index),
            )
        else:
            mark_workflow_partial(self.device_root, acquisition_status)

    def safe_uninstall(self, investigator_choice: str = "uninstall") -> Dict[str, Any]:
        """Uninstall only when workflow complete and investigator confirms."""
        if investigator_choice == "keep":
            record = load_connector_record(self.device_root)
            record.connector_removed = False
            record.investigator_removal_choice = "keep"
            save_connector_record(self.device_root, record)
            return {"status": "kept", "connector_removed": False}

        allowed, blockers = can_uninstall_connector(self.device_root)
        if not allowed:
            self.log("INFO", f"Connector uninstall blocked: {', '.join(blockers)}")
            return {"status": "blocked", "blockers": blockers, "connector_removed": False}

        return uninstall_connector(
            self.run_adb,
            self.device_root,
            investigator_choice="uninstall",
        )

    def summary_fields(self) -> Dict[str, Any]:
        record = load_connector_record(self.device_root)
        return {
            "connector_installed": record.connector_installed,
            "connector_version": record.connector_version,
            "installation_time": record.installation_time,
            "collection_start": record.collection_start,
            "collection_end": record.collection_end,
            "connector_removed": record.connector_removed,
            "removal_time": record.removal_time,
        }

    @staticmethod
    def connector_still_installed_after_crash(device_root: Path, run_adb: Callable[..., str]) -> bool:
        record = load_connector_record(device_root)
        if not record.connector_installed:
            return False
        if record.connector_removed:
            return False
        return is_connector_installed(run_adb)
