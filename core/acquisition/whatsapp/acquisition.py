"""Single-artifact WhatsApp acquisition helpers (Phase 5.2)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from core.acquisition.base import CollectorContext
from core.acquisition.shell_utils import (
    FAILURE_MISSING,
    FAILURE_PERMISSION_DENIED,
    FAILURE_SANDBOX_RESTRICTED,
    classify_adb_failure,
    is_sandbox_path,
    log_level_for_failure,
    normalize_failure_reason,
    quote_shell_path,
    run_shell_find_files,
    run_shell_path_exists,
)
from core.acquisition.whatsapp.artifact_hasher import hash_artifact
from core.acquisition.whatsapp.artifact_queue import (
    STATUS_ACQUIRED,
    STATUS_CORRUPTED,
    STATUS_DUPLICATE,
    STATUS_HASH_FAILED,
    STATUS_MISSING,
    STATUS_PENDING,
    STATUS_PERMISSION_DENIED,
    STATUS_SANDBOX_RESTRICTED,
    STATUS_UNSUPPORTED,
    QueueItem,
    infer_parser_ready,
    infer_recoverability,
)
from core.evidence.classifier import EvidenceClassifier


DIRECTORY_ARTIFACT_TYPES = frozenset({"media_directory", "backup_directory", "logs", "cache", "temporary", "exported_chat"})

DATABASE_EXTENSIONS = frozenset({".db", ".sqlite", ".sqlite3", ".db3", ".crypt12", ".crypt14", ".crypt15"})


class WhatsAppArtifactAcquirer:
    """Acquire one queued WhatsApp artifact using lawful ADB pull operations."""

    def __init__(self, ctx: CollectorContext) -> None:
        self.ctx = ctx
        self._known_hashes: Set[str] = {
            entry.get("sha256") or entry.get("hash") or ""
            for entry in ctx.evidence_index
            if entry.get("sha256") or entry.get("hash")
        }
        profile = getattr(ctx, "android_profile", None)
        self._allow_sandbox_access = bool(
            profile is not None and getattr(profile, "root_state", "") == "ROOTED"
        )

    def acquire(self, item: QueueItem) -> QueueItem:
        """Attempt acquisition for one queue item; never raises."""
        if item.status != STATUS_PENDING:
            item.recoverability = infer_recoverability(item.status, item.artifact_type)
            return item

        if is_sandbox_path(item.path) and not self._allow_sandbox_access:
            return self._finalize(item, STATUS_SANDBOX_RESTRICTED, FAILURE_SANDBOX_RESTRICTED)

        try:
            if not run_shell_path_exists(self.ctx.run_adb, item.path, self.ctx.discovery_timeout):
                return self._finalize(item, STATUS_MISSING, FAILURE_MISSING)
        except Exception as exc:
            reason = normalize_failure_reason(classify_adb_failure(exc, item.path), item.path)
            status = STATUS_PERMISSION_DENIED if reason == FAILURE_PERMISSION_DENIED else STATUS_UNSUPPORTED
            return self._finalize(item, status, reason)

        if item.artifact_type in DIRECTORY_ARTIFACT_TYPES:
            return self._acquire_directory(item)
        return self._acquire_file(item)

    def _pull_remote_file(self, remote_path: str, local_path: Path) -> tuple[bool, str]:
        """Pull one remote file, using a rooted staging copy for sandbox paths when allowed."""
        reason = FAILURE_MISSING
        try:
            self.ctx.run_adb(["pull", remote_path, str(local_path)], timeout=self.ctx.pull_timeout)
            if local_path.exists() and local_path.stat().st_size > 0:
                return True, ""
        except Exception as exc:
            reason = normalize_failure_reason(classify_adb_failure(exc, remote_path), remote_path)

        if not self._allow_sandbox_access or not is_sandbox_path(remote_path):
            return False, reason

        staging_dir = f"{self.ctx.storage_root.rstrip('/')}/MFT-Pro-staging"
        staging_path = f"{staging_dir}/{local_path.name}"
        remote_q = quote_shell_path(remote_path)
        staging_q = quote_shell_path(staging_path)
        dir_q = quote_shell_path(staging_dir)
        try:
            self.ctx.run_adb(
                ["shell", f"su -c 'mkdir -p {dir_q} && cp {remote_q} {staging_q}'"],
                timeout=self.ctx.pull_timeout,
            )
            self.ctx.run_adb(["pull", staging_path, str(local_path)], timeout=self.ctx.pull_timeout)
            self.ctx.run_adb(["shell", f"su -c 'rm -f {staging_q}'"], timeout=self.ctx.discovery_timeout)
            if local_path.exists() and local_path.stat().st_size > 0:
                return True, ""
        except Exception as exc:
            reason = normalize_failure_reason(classify_adb_failure(exc, remote_path), remote_path)
        return False, reason

    def _acquire_file(self, item: QueueItem) -> QueueItem:
        local_path = self._local_destination(item, Path(item.path).name)
        self.ctx.diagnostic("INFO", f"WHATSAPP ACQUIRE FILE: {item.path} -> {local_path}")
        pulled, reason = self._pull_remote_file(item.path, local_path)
        if not pulled:
            if reason == FAILURE_PERMISSION_DENIED:
                return self._finalize(item, STATUS_PERMISSION_DENIED, reason)
            if reason == FAILURE_SANDBOX_RESTRICTED:
                return self._finalize(item, STATUS_SANDBOX_RESTRICTED, reason)
            return self._finalize(item, STATUS_UNSUPPORTED, reason or FAILURE_MISSING)

        return self._register_file(item, local_path)

    def _should_acquire_directory_file(self, item: QueueItem, remote_file: str) -> bool:
        lowered = remote_file.lower()
        name = Path(remote_file).name.lower()
        if item.artifact_type == "exported_chat":
            return name.endswith(".txt") or "whatsapp" in lowered
        if item.artifact_type == "backup_directory" and item.path.rstrip("/").endswith("Databases"):
            return any(name.endswith(ext) for ext in DATABASE_EXTENSIONS) or name in {"msgstore.db-wal", "wa.db-wal", "msgstore.db-shm", "wa.db-shm"}
        return True

    def _acquire_directory(self, item: QueueItem) -> QueueItem:
        files, failure_reason = run_shell_find_files(
            self.ctx.run_adb,
            item.path,
            self.ctx.discovery_timeout,
            allow_sandbox_access=self._allow_sandbox_access,
        )
        if failure_reason == FAILURE_SANDBOX_RESTRICTED:
            return self._finalize(item, STATUS_SANDBOX_RESTRICTED, failure_reason)
        if failure_reason == FAILURE_PERMISSION_DENIED:
            return self._finalize(item, STATUS_PERMISSION_DENIED, failure_reason)
        if failure_reason or not files:
            return self._finalize(item, STATUS_MISSING, failure_reason or FAILURE_MISSING)

        acquired = 0
        last_local: Optional[Path] = None
        last_sha = ""
        for remote_file in files:
            if not self._should_acquire_directory_file(item, remote_file):
                continue
            local_file = self._local_destination(item, Path(remote_file).name)
            local_file.parent.mkdir(parents=True, exist_ok=True)
            pulled, reason = self._pull_remote_file(remote_file, local_file)
            if not pulled:
                level = log_level_for_failure(reason)
                self.ctx.diagnostic(level, f"WHATSAPP PULL FAILED: {remote_file} :: {reason}")
                if self.ctx.report_file_failed is not None:
                    try:
                        self.ctx.report_file_failed(remote_file, reason)
                    except Exception:
                        pass
                continue
            registered = self._register_file(item, local_file, remote_source=remote_file, finalize=False)
            if registered.status == STATUS_ACQUIRED:
                acquired += 1
                last_local = local_file
                last_sha = registered.sha256

        if acquired == 0:
            return self._finalize(item, STATUS_MISSING, "no files acquired from directory")

        item.files_acquired = acquired
        item.destination_path = str(last_local) if last_local else item.destination_path
        item.sha256 = last_sha
        item.status = STATUS_ACQUIRED
        item.reason = f"acquired {acquired} file(s)"
        item.parser_ready = infer_parser_ready(item.artifact_type, item.artifact_name, item.status)
        item.recoverability = infer_recoverability(item.status, item.artifact_type)
        item.acquired_at = datetime.now().isoformat()
        return item

    def _register_file(
        self,
        item: QueueItem,
        local_path: Path,
        *,
        remote_source: Optional[str] = None,
        finalize: bool = True,
    ) -> QueueItem:
        hash_result = hash_artifact(local_path)
        if not hash_result.success:
            result = self._finalize(item, STATUS_HASH_FAILED, hash_result.error or "hash failed")
            if finalize:
                return result
            item.status = STATUS_HASH_FAILED
            return item

        if hash_result.sha256 in self._known_hashes:
            result = self._finalize(item, STATUS_DUPLICATE, "duplicate sha256")
            if finalize:
                return result
            item.status = STATUS_DUPLICATE
            return item

        category, subcategory = EvidenceClassifier.classify_artifact(
            remote_source or item.path,
            local_path,
        )
        relative_path = local_path.relative_to(self.ctx.device_root).as_posix()
        entry = {
            "category": category,
            "subcategory": subcategory,
            "path": relative_path,
            "size": hash_result.size,
            "hash": hash_result.sha256,
            "sha256": hash_result.sha256,
            "md5": hash_result.md5,
            "created": datetime.now().isoformat(),
            "modified": datetime.fromtimestamp(local_path.stat().st_mtime).isoformat(),
            "source": item.application,
            "source_path": remote_source or item.path,
            "collector": "whatsapp_media",
            "artifact_type": item.artifact_type,
            "artifact_id": item.artifact_id,
            "parser_ready": infer_parser_ready(item.artifact_type, item.artifact_name, STATUS_ACQUIRED),
            "recoverability": infer_recoverability(STATUS_ACQUIRED, item.artifact_type),
        }
        self.ctx.evidence_index.append(entry)
        self._known_hashes.add(hash_result.sha256)

        evidence_id = None
        if self.ctx.register_evidence is not None:
            try:
                registered = self.ctx.register_evidence(entry)
                if registered and registered.get("id") is not None:
                    evidence_id = int(registered["id"])
            except Exception:
                pass

        if self.ctx.report_file_progress is not None:
            try:
                self.ctx.report_file_progress(hash_result.size, relative_path)
            except Exception:
                try:
                    self.ctx.report_file_progress(hash_result.size)
                except Exception:
                    pass

        item.destination_path = relative_path
        item.sha256 = hash_result.sha256
        item.evidence_id = evidence_id
        item.files_acquired = max(item.files_acquired, 1)
        item.status = STATUS_ACQUIRED
        item.reason = ""
        item.parser_ready = entry["parser_ready"]
        item.recoverability = entry["recoverability"]
        item.acquired_at = datetime.now().isoformat()

        if finalize:
            return item
        return item

    @staticmethod
    def _evidence_subfolder(artifact_type: str, path: str = "") -> str:
        normalized = (path or "").replace("\\", "/").rstrip("/")
        if artifact_type == "backup_directory" and normalized.endswith("Databases"):
            return "whatsapp_databases"
        mapping = {
            "sqlite_database": "whatsapp_databases",
            "contact_database": "whatsapp_databases",
            "wal_file": "whatsapp_databases",
            "shm_file": "whatsapp_databases",
            "encrypted_backup": "whatsapp_databases",
            "exported_chat": "whatsapp_chats",
            "backup_directory": "whatsapp_documents",
            "media_directory": "whatsapp_media",
            "preferences": "whatsapp_documents",
        }
        return mapping.get(artifact_type, "whatsapp_media")

    def _local_destination(self, item: QueueItem, filename: str) -> Path:
        subfolder = self._evidence_subfolder(item.artifact_type, item.path)
        safe_name = filename.replace(" ", "_")
        return (
            self.ctx.evidence_root
            / subfolder
            / item.package_name
            / item.artifact_type
            / safe_name
        )

    def _finalize(self, item: QueueItem, status: str, reason: str) -> QueueItem:
        item.status = status
        item.reason = reason
        item.parser_ready = infer_parser_ready(item.artifact_type, item.artifact_name, status)
        item.recoverability = infer_recoverability(status, item.artifact_type)
        return item
