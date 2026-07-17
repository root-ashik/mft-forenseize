"""Shared infrastructure for acquisition collectors.

Every collector owns exactly one artifact type and receives a
:class:`CollectorContext` with the filesystem paths, adb runner, and
logging hooks it needs. The private helpers on :class:`BaseCollector`
(evidence index bookkeeping, remote file discovery, adb pull staging)
were previously duplicated inline across every ``extract_*`` method on
the monolithic ``ExtractionManager``; they now live in exactly one place.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from time import perf_counter
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, Iterator, List, Optional, Set, Tuple

if TYPE_CHECKING:
    from core.android.android_profile import AndroidProfile
    from core.android.storage_profiles import StorageLayout
    from core.acquisition.path_probe import PathProbeCache

from core.acquisition.adb_safety import cap_adb_timeout
from core.acquisition.shell_utils import (
    FAILURE_MISSING,
    FAILURE_SANDBOX_RESTRICTED,
    classify_adb_failure,
    log_level_for_failure,
    normalize_failure_reason,
    run_shell_find_files,
    run_shell_path_exists,
)
from core.evidence.classifier import EvidenceClassifier
from core.hashing.engine import hash_file_dual

#: Historical default, used only if storage discovery cannot resolve a root
#: (kept so acquisition never fails outright just because discovery failed).
DEFAULT_STORAGE_ROOT = "/storage/emulated/0"


@dataclass
class CollectorContext:
    """Runtime dependencies shared by every acquisition collector.

    ``run_adb``, ``log``, ``diagnostic``, and ``write_log`` are callables
    owned by :class:`core.extraction_manager.ExtractionManager` so that
    log message formats, the in-memory log buffer, and progress/log
    callbacks behave identically to the pre-refactor implementation.
    """

    adb_manager: Any
    case_number: str
    device_id: str
    device_root: Path
    evidence_root: Path
    run_adb: Callable[..., str]
    log: Callable[[str, str], str]
    diagnostic: Callable[..., str]
    write_log: Callable[[str, str], None]
    evidence_index: List[Dict[str, Any]]
    discovery_timeout: int
    pull_timeout: int
    #: Resolved once per acquisition by ``discovery.discover_storage_root``
    #: instead of every collector hardcoding ``/storage/emulated/0``.
    storage_root: str = DEFAULT_STORAGE_ROOT
    #: Phase 10.1: universal Android profile built before acquisition planning.
    android_profile: Optional["AndroidProfile"] = None
    #: Phase 10.1: dynamically discovered storage volumes and standard folders.
    storage_layout: Optional["StorageLayout"] = None
    #: Cached path probes shared across discovery, inventory, and collectors.
    path_probe: Optional["PathProbeCache"] = None
    #: Populated by the pre-acquisition discovery pass and reused by the
    #: pull step, so the device is only scanned once per remote root.
    discovered_files: Dict[str, List[str]] = field(default_factory=dict)
    #: Destination-relative paths already present from a prior (interrupted)
    #: run, used to skip re-pulling already-acquired files on resume.
    resume_completed_paths: Set[str] = field(default_factory=set)
    #: Optional hook invoked with a file's size (bytes) each time it is
    #: added to the evidence index, for :mod:`core.acquisition.telemetry`.
    report_file_progress: Optional[Callable[[int], None]] = None
    #: Phase 3.2: invoked with the same dict appended to ``evidence_index``
    #: immediately after a file is hashed, so every artifact follows
    #: Acquire -> Hash -> Register -> Commit -> Continue instead of a
    #: single batch pass at the end of the run. Wired by
    #: :class:`core.acquisition.engine.AcquisitionEngine` to persist an
    #: ``evidence`` table row via ``EvidenceManager``/``EvidenceRepository``.
    register_evidence: Optional[Callable[[Dict[str, Any]], Optional[Dict[str, Any]]]] = None
    #: Phase 3.2: invoked with ``(identifier, reason)`` when a single file's
    #: pull attempt fails; acquisition continues with the remaining files
    #: instead of aborting the whole stage over one bad file. Used to track
    #: the ``acquisitions.files_failed`` counter.
    report_file_failed: Optional[Callable[[str, str], None]] = None
    #: Phase 3.2: invoked with the remote identifier when a file is skipped
    #: because a prior (interrupted) run already acquired it. Used to track
    #: the ``acquisitions.files_skipped`` counter.
    report_file_skipped: Optional[Callable[[str], None]] = None
    #: Phase 7.6: invoked with ``(path, reason, collector)`` when an artifact
    #: or folder is skipped (permission denied, sandbox, empty, missing path).
    report_artifact_skipped: Optional[Callable[[str, str, str], None]] = None
    #: Phase 7.9: invoked with a diagnostic dict for each artifact event.
    report_artifact_diagnostic: Optional[Callable[[Dict[str, Any]], None]] = None
    #: Phase 7.9: update live progress context (stage, application, artifact).
    set_progress_context: Optional[Callable[[str, str, str], None]] = None
    #: Emit live pipeline messages during collector acquisition (e.g. Collecting WhatsApp Media).
    emit_pipeline_message: Optional[Callable[[str], None]] = None
    #: Emit live messages during the acquisition stage (15–75% band).
    emit_acquisition_message: Optional[Callable[[str], None]] = None
    #: Set expected file count for the current collector folder pull.
    set_stage_files_total: Optional[Callable[[int], None]] = None


class BaseCollector:
    """Base class for a single-artifact acquisition collector."""

    #: Machine-readable stage key, used as the ``run_full_acquisition`` result key.
    name: str = "collector"
    #: Human-readable label used in progress/log messages.
    label: str = "Collector"

    def __init__(self, context: CollectorContext) -> None:
        self.ctx = context

    def _iter_installed_packages(self, packages: Iterator[Any]) -> Iterator[Any]:
        """Skip messaging packages that are not installed on the connected device."""
        cache = getattr(getattr(self.ctx, "path_probe", None), "_adb_cache", None)
        if cache is None:
            yield from packages
            return
        installed = cache.load_installed_packages(timeout=self.ctx.discovery_timeout)
        for package in packages:
            if package.package_name in installed:
                yield package

    def collect(self) -> Dict[str, Any]:
        """Perform the acquisition and return a status dict.

        Expected shape: ``{"status": "success"|"error", "path": str, ...}``.
        """
        raise NotImplementedError

    def safe_collect(self) -> Dict[str, Any]:
        """Run :meth:`collect` and never raise — return partial results on failure."""
        from core.acquisition.collector_trace import collector_trace

        collector_trace.enter_collector(self.name, self.label)
        try:
            from core.debug.context import runtime_context
            from core.debug.watchdog import acquisition_watchdog

            runtime_context.update(current_collector=self.name, current_application=self.label)
            acquisition_watchdog.stage_start("Acquisition", detail=f"Collector {self.label}")
            self.ctx.log("INFO", f"Collector start: {self.label}")
            self.ctx.diagnostic("INFO", f"COLLECTOR ENTER: {self.name}")
            result = self.collect()
            if isinstance(result, dict) and result.get("status") == "error":
                acquisition_watchdog.stage_end("Acquisition", detail=f"{self.label} partial", status="partial")
                self.ctx.diagnostic("INFO", f"COLLECTOR EXIT: {self.name} status=partial")
                collector_trace.exit_collector(self.name, status="partial")
                return {**result, "status": "partial", "collector_failed": True}
            acquisition_watchdog.stage_end("Acquisition", detail=self.label, status="success")
            self.ctx.diagnostic("INFO", f"COLLECTOR EXIT: {self.name} status=success")
            collector_trace.exit_collector(self.name, status="success")
            return result
        except Exception as exc:
            reason = normalize_failure_reason(classify_adb_failure(exc), self.name)
            level = log_level_for_failure(reason)
            self.ctx.log("WARNING" if level == "WARNING" else "INFO", f"{self.label}: {reason}")
            self.ctx.diagnostic(level, f"{self.label} partial failure :: {reason}")
            try:
                from core.debug.watchdog import acquisition_watchdog

                acquisition_watchdog.stage_end("Acquisition", detail=f"{self.label} failed", status="error")
                self.ctx.diagnostic("INFO", f"COLLECTOR EXIT: {self.name} status=collector_failed")
            except Exception:
                pass
            collector_trace.exit_collector(self.name, status="error")
            if self.ctx.report_artifact_skipped is not None:
                try:
                    self.ctx.report_artifact_skipped(self.name, reason, self.name)
                except Exception:
                    pass
            if self.ctx.report_artifact_diagnostic is not None:
                try:
                    self.ctx.report_artifact_diagnostic(
                        {
                            "event": "acquisition",
                            "artifact_path": self.name,
                            "acquisition_attempted": True,
                            "success": False,
                            "failure_reason": reason,
                            "collector": self.name,
                            "application": self.label,
                        }
                    )
                except Exception:
                    pass
            return {
                "status": "partial",
                "collector_failed": True,
                "error": reason,
                "path": str(self.ctx.evidence_root),
            }

    def get_remote_roots(self) -> List[str]:
        """Remote device paths this collector pulls from.

        Used by the pre-acquisition discovery pass
        (:func:`core.acquisition.discovery.run_discovery_pass`) to
        summarize what will be acquired before any file is pulled.
        Non-pull collectors (device info, apps, contacts, inventory)
        return an empty list -- there is nothing to discover up front.
        """
        return []

    def _accessible_storage_roots(self) -> List[str]:
        """All user-accessible storage roots for this device (primary + SD)."""
        if self.ctx.storage_layout is not None:
            roots = self.ctx.storage_layout.unique_accessible_roots()
            if roots:
                return roots
        return [self.ctx.storage_root.rstrip("/")]

    # -- filesystem helpers ---------------------------------------------

    def _ensure_dir(self, path: Path) -> Path:
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _write_json(self, path: Path, payload: Dict[str, Any]) -> None:
        import json

        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)

    def _hash_file(self, path: Path) -> Tuple[str, str]:
        """Hash ``path`` once, returning ``(sha256_hex, md5_hex)``.

        Computing both digests here (during acquisition) means the
        manifest-generation step can reuse them instead of re-reading and
        re-hashing every file a second time.
        """
        sha256_hex, md5_hex, _size = hash_file_dual(path)
        return sha256_hex, md5_hex

    def _append_evidence_index_entry(
        self,
        path: Path,
        category: str,
        subcategory: str,
        source: str,
        source_path: Optional[str] = None,
        *,
        recovered: bool = False,
        deleted: bool = False,
        recovery_source: Optional[str] = None,
    ) -> None:
        if not path.exists():
            return
        stat_result = path.stat()
        relative_path = path.relative_to(self.ctx.device_root).as_posix()
        sha256_hex, md5_hex = self._hash_file(path)
        entry = {
            "category": category,
            "subcategory": subcategory,
            "path": relative_path,
            "size": stat_result.st_size,
            "hash": sha256_hex,
            "sha256": sha256_hex,
            "md5": md5_hex,
            "created": datetime.fromtimestamp(stat_result.st_ctime).isoformat(),
            "modified": datetime.fromtimestamp(stat_result.st_mtime).isoformat(),
            "source": source,
            "source_path": source_path or source,
            "collector": self.name,
        }
        if recovered:
            entry["recovered_flag"] = 1
        if deleted:
            entry["deleted_flag"] = 1
        if recovery_source:
            entry["recovery_source"] = recovery_source
        self.ctx.evidence_index.append(entry)

        # Acquire -> Hash (above) -> Register -> Commit -> Continue: every
        # artifact is written to the evidence database the moment it is
        # hashed, instead of waiting for a batch pass at the end of the run.
        if self.ctx.register_evidence is not None:
            try:
                self.ctx.register_evidence(entry)
            except Exception:
                pass

        if self.ctx.report_file_progress is not None:
            try:
                self.ctx.report_file_progress(stat_result.st_size, relative_path)
            except TypeError:
                try:
                    self.ctx.report_file_progress(stat_result.st_size)
                except Exception:
                    pass
            except Exception:
                pass

    def _write_text(self, path: Path, content: str, category: str, subcategory: str, source: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        self._append_evidence_index_entry(path, category, subcategory, source)

    def _categorize_artifact(self, source: str, file_path: Path) -> Tuple[str, str]:
        return EvidenceClassifier.classify_artifact(source, file_path)

    # -- remote (adb) helpers ---------------------------------------------

    def _discover_remote_files(self, root_path: str) -> List[str]:
        cached = self.ctx.discovered_files.get(root_path)
        if cached is not None:
            return cached

        self.ctx.diagnostic("INFO", f"REMOTE FILE LIST START timeout={self.ctx.discovery_timeout}s: {root_path}")
        files, failure_reason = run_shell_find_files(self.ctx.run_adb, root_path, self.ctx.discovery_timeout)

        if failure_reason == FAILURE_MISSING:
            self.ctx.diagnostic("INFO", f"Missing: {root_path}")
            if self.ctx.report_artifact_skipped is not None:
                try:
                    self.ctx.report_artifact_skipped(root_path, FAILURE_MISSING, self.name)
                except Exception:
                    pass
        elif failure_reason == FAILURE_SANDBOX_RESTRICTED:
            self.ctx.diagnostic("INFO", f"Sandbox restricted: {root_path}")
            if self.ctx.report_artifact_skipped is not None:
                try:
                    self.ctx.report_artifact_skipped(root_path, FAILURE_SANDBOX_RESTRICTED, self.name)
                except Exception:
                    pass
        elif failure_reason:
            level = log_level_for_failure(failure_reason)
            self.ctx.diagnostic(level, f"REMOTE FILE LIST FAILED: {root_path} :: {failure_reason}")

        if not files and not failure_reason:
            self.ctx.diagnostic("INFO", f"REMOTE FILE LIST EMPTY: {root_path}")

        self.ctx.diagnostic("INFO", f"REMOTE FILE LIST END: {root_path} files={len(files)}")
        self.ctx.discovered_files[root_path] = files
        if self.ctx.report_artifact_diagnostic is not None:
            try:
                discovery_result = "found" if files else (failure_reason or "empty")
                self.ctx.report_artifact_diagnostic(
                    {
                        "event": "discovery",
                        "artifact_path": root_path,
                        "discovery_result": discovery_result,
                        "file_count": len(files),
                        "failure_reason": failure_reason,
                        "collector": self.name,
                    }
                )
            except Exception:
                pass
        return files

    def _list_remote_files(self, root_path: str, extensions: List[str]) -> List[str]:
        if not extensions:
            return []

        files = self._discover_remote_files(root_path)
        if not files:
            return []

        allowed_suffixes = {ext.lower().lstrip(".") for ext in extensions}
        filtered_files = [path for path in files if Path(path).suffix.lower().lstrip(".") in allowed_suffixes]
        self.ctx.diagnostic("INFO", f"REMOTE FILE LIST FILTERED: {root_path} files={len(filtered_files)}")
        return filtered_files

    def _pull_remote_path(
        self,
        remote_path: str,
        local_path: Path,
        stage_label: Optional[str] = None,
        source_hint: str = "",
        *,
        recovered: bool = False,
        deleted: bool = False,
        recovery_source: Optional[str] = None,
        preserve_category: Optional[str] = None,
    ) -> bool:
        """Pull every file under ``remote_path`` on a best-effort, per-file basis.

        A single file's pull failure is logged and counted (via
        ``ctx.report_file_failed``) but does not abort the rest of the
        folder -- returns ``False`` only for a systemic failure (the
        initial remote file listing itself failing), not for individual
        file errors, so one bad file can never mask hundreds of
        successfully acquired ones.
        """
        local_path = self._ensure_dir(local_path)
        stage_name = stage_label or Path(remote_path).name
        self.ctx.log("INFO", f"Extracting {stage_name}...")
        self.ctx.diagnostic("INFO", f"ADB PULL START timeout={self.ctx.pull_timeout}s: {remote_path} -> {local_path}")

        try:
            if not run_shell_path_exists(self.ctx.run_adb, remote_path, self.ctx.pull_timeout):
                self.ctx.diagnostic("INFO", f"Missing: {remote_path}")
                if self.ctx.report_artifact_skipped is not None:
                    try:
                        self.ctx.report_artifact_skipped(remote_path, FAILURE_MISSING, self.name)
                    except Exception:
                        pass
                if self.ctx.report_artifact_diagnostic is not None:
                    try:
                        self.ctx.report_artifact_diagnostic(
                            {
                                "event": "discovery",
                                "artifact_path": remote_path,
                                "discovery_result": FAILURE_MISSING,
                                "failure_reason": FAILURE_MISSING,
                                "collector": self.name,
                            }
                        )
                    except Exception:
                        pass
                return True

            files = self._discover_remote_files(remote_path)
            if not files:
                self.ctx.diagnostic("INFO", f"No files discovered under {remote_path}")
                skip_reason = FAILURE_MISSING
                if self.ctx.discovered_files.get(remote_path) is not None and remote_path in self.ctx.discovered_files:
                    skip_reason = "empty folder"
                if self.ctx.report_artifact_skipped is not None:
                    try:
                        self.ctx.report_artifact_skipped(remote_path, skip_reason, self.name)
                    except Exception:
                        pass
                return True

            file_count = len(files)
            if self.ctx.set_stage_files_total is not None:
                try:
                    self.ctx.set_stage_files_total(file_count)
                except Exception:
                    pass
            self.ctx.diagnostic("INFO", f"Large folder check stage={stage_name} files={file_count}")
            for index, remote_file in enumerate(files, start=1):
                relative_path = Path(remote_file)
                try:
                    relative_path = relative_path.relative_to(remote_path)
                except ValueError:
                    relative_path = Path(remote_file).name

                local_file = local_path / relative_path

                if self.ctx.resume_completed_paths:
                    category, subcategory = self._categorize_artifact(source_hint or remote_file, Path(remote_file))
                    prospective_target = self.ctx.evidence_root / subcategory / Path(remote_file).name
                    try:
                        prospective_relative = prospective_target.relative_to(self.ctx.device_root).as_posix()
                    except ValueError:
                        prospective_relative = None
                    if prospective_relative and prospective_relative in self.ctx.resume_completed_paths:
                        self.ctx.diagnostic("INFO", f"RESUME SKIP (already acquired): {remote_file}")
                        if self.ctx.report_file_skipped is not None:
                            try:
                                self.ctx.report_file_skipped(remote_file)
                            except Exception:
                                pass
                        continue

                local_file.parent.mkdir(parents=True, exist_ok=True)
                if index == 1 or index == file_count or index % 25 == 0:
                    self.ctx.diagnostic("INFO", f"Extracting {stage_name} [{index}/{file_count}] -> {remote_file}")
                if self.ctx.set_progress_context is not None:
                    try:
                        self.ctx.set_progress_context(stage_name, self.label, Path(remote_file).name)
                    except Exception:
                        pass
                pull_start = perf_counter()
                pull_timeout = cap_adb_timeout(self.ctx.pull_timeout)
                if not run_shell_path_exists(self.ctx.run_adb, remote_file, pull_timeout):
                    reason = FAILURE_MISSING
                    self.ctx.diagnostic("INFO", f"Missing: {remote_file}")
                    if self.ctx.report_file_failed is not None:
                        try:
                            self.ctx.report_file_failed(remote_file, reason)
                        except Exception:
                            pass
                    continue
                try:
                    self.ctx.run_adb(["pull", remote_file, str(local_file)], timeout=pull_timeout)
                except Exception as exc:
                    reason = normalize_failure_reason(classify_adb_failure(exc, remote_file), remote_file)
                    level = log_level_for_failure(reason)
                    self.ctx.diagnostic(level if level != "INFO" else "ADB ERROR", f"{stage_name} {remote_file} :: {reason}")
                    if self.ctx.report_file_failed is not None:
                        try:
                            self.ctx.report_file_failed(remote_file, reason)
                        except Exception:
                            pass
                    if self.ctx.report_artifact_diagnostic is not None:
                        try:
                            self.ctx.report_artifact_diagnostic(
                                {
                                    "event": "acquisition",
                                    "artifact_path": remote_file,
                                    "artifact_name": Path(remote_file).name,
                                    "acquisition_attempted": True,
                                    "success": False,
                                    "elapsed_seconds": perf_counter() - pull_start,
                                    "bytes_transferred": 0,
                                    "failure_reason": reason,
                                    "collector": self.name,
                                    "application": self.label,
                                }
                            )
                        except Exception:
                            pass
                    continue
                pull_elapsed = perf_counter() - pull_start
                if local_file.exists():
                    category, subcategory = self._categorize_artifact(source_hint or remote_file, local_file)
                    if preserve_category:
                        category = preserve_category
                    target_dir = self._ensure_dir(self.ctx.evidence_root / subcategory)
                    target_path = target_dir / local_file.name
                    if target_path.exists():
                        target_path.unlink()
                    target_path.write_bytes(local_file.read_bytes())
                    self._append_evidence_index_entry(
                        target_path,
                        category,
                        subcategory,
                        source_hint or remote_file,
                        source_path=remote_file,
                        recovered=recovered,
                        deleted=deleted,
                        recovery_source=recovery_source or source_hint or remote_path,
                    )
                    if self.ctx.report_artifact_diagnostic is not None:
                        try:
                            file_size = target_path.stat().st_size if target_path.exists() else 0
                            self.ctx.report_artifact_diagnostic(
                                {
                                    "event": "acquisition",
                                    "artifact_path": remote_file,
                                    "artifact_name": Path(remote_file).name,
                                    "discovery_result": "found",
                                    "acquisition_attempted": True,
                                    "success": True,
                                    "elapsed_seconds": pull_elapsed,
                                    "bytes_transferred": file_size,
                                    "collector": self.name,
                                    "application": self.label,
                                }
                            )
                        except Exception:
                            pass
            self.ctx.diagnostic("INFO", f"ADB PULL END timeout={self.ctx.pull_timeout}s: {remote_path} -> {local_path}")
            return True
        except Exception as exc:
            reason = normalize_failure_reason(classify_adb_failure(exc, remote_path), remote_path)
            level = log_level_for_failure(reason)
            self.ctx.diagnostic(level, f"{stage_name} :: {reason}")
            if self.ctx.report_artifact_skipped is not None:
                try:
                    self.ctx.report_artifact_skipped(remote_path, reason, self.name)
                except Exception:
                    pass
            return True
