"""Automatic storage discovery and the pre-acquisition artifact discovery pass."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, Dict, List

from core.acquisition.shell_utils import (
    classify_adb_failure,
    log_level_for_failure,
    run_shell_find_files,
    shell_du_command,
    shell_is_directory_command,
)

if TYPE_CHECKING:
    from core.acquisition.base import BaseCollector, CollectorContext

DEFAULT_STORAGE_CANDIDATES = ("/storage/emulated/0", "/sdcard", "/storage/self/primary")


def discover_storage_root(run_adb: Callable[..., str], timeout: int = 30) -> str:
    """Resolve the device's primary external storage root."""
    try:
        output = run_adb(["shell", "echo $EXTERNAL_STORAGE"], timeout=timeout)
        candidate = (output or "").strip()
        if candidate.startswith("/"):
            return candidate
    except Exception:
        pass

    for candidate in DEFAULT_STORAGE_CANDIDATES:
        try:
            output = run_adb(["shell", shell_is_directory_command(candidate)], timeout=timeout)
            if (output or "").strip() == "OK":
                return candidate
        except Exception:
            continue

    return DEFAULT_STORAGE_CANDIDATES[0]


def _list_remote_files(ctx: "CollectorContext", root_path: str) -> List[str]:
    ctx.diagnostic("INFO", f"DISCOVERY LIST START timeout={ctx.discovery_timeout}s: {root_path}")
    files, failure_reason = run_shell_find_files(ctx.run_adb, root_path, ctx.discovery_timeout)
    if failure_reason:
        level = log_level_for_failure(failure_reason)
        ctx.diagnostic(level, f"DISCOVERY LIST FAILED: {root_path} :: {failure_reason}")
    ctx.diagnostic("INFO", f"DISCOVERY LIST END: {root_path} files={len(files)}")
    return files


def _estimate_remote_size_bytes(ctx: "CollectorContext", root_path: str) -> int:
    try:
        output = ctx.run_adb(["shell", shell_du_command(root_path)], timeout=ctx.discovery_timeout)
        first_token = (output or "").strip().split()[0]
        return int(first_token) * 1024
    except Exception as exc:
        reason = classify_adb_failure(exc, root_path)
        level = log_level_for_failure(reason)
        ctx.diagnostic(level, f"DISCOVERY SIZE ESTIMATE FAILED: {root_path} :: {reason}")
        return 0


def run_discovery_pass(
    ctx: "CollectorContext",
    collectors: Dict[str, "BaseCollector"],
    stage_names: List[str],
) -> Dict[str, Any]:
    """Enumerate remote files for every pull-based stage in ``stage_names``."""
    summary: Dict[str, Any] = {}
    for stage_name in stage_names:
        collector = collectors.get(stage_name)
        if collector is None:
            continue

        roots = collector.get_remote_roots()
        if not roots:
            continue

        file_count = 0
        estimated_size_bytes = 0
        for root in roots:
            files = ctx.discovered_files.get(root)
            if files is None:
                files = _list_remote_files(ctx, root)
                ctx.discovered_files[root] = files
            file_count += len(files)
            estimated_size_bytes += _estimate_remote_size_bytes(ctx, root)

        summary[stage_name] = {
            "label": collector.label,
            "roots": list(roots),
            "file_count": file_count,
            "estimated_size_bytes": estimated_size_bytes,
        }
        ctx.diagnostic(
            "INFO",
            f"DISCOVERY SUMMARY: {collector.label} files={file_count} estimated_size={estimated_size_bytes}",
        )

    return summary
