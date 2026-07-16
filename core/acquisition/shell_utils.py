"""Safe quoting and classification for ADB shell filesystem operations."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, List, Optional, Tuple

from core.utils.exceptions import ADBCommandError, ADBError, ADBTimeoutError

#: Cap path listings so large media trees cannot stall acquisition.
COLLECTION_FIND_MAX_FILES = 5000
#: Messaging media folders store files directly under the leaf directory.
FLAT_MEDIA_FOLDER_PREFIXES = (
    "Telegram ",
    "WhatsApp ",
    "Instagram ",
    "Signal ",
    "Messenger ",
)

#: Standard failure reasons recorded in acquisition diagnostics.
FAILURE_MISSING = "Missing"
FAILURE_PERMISSION_DENIED = "Permission denied"
FAILURE_SANDBOX_RESTRICTED = "Sandbox restricted"
FAILURE_TIMEOUT = "Timeout"
FAILURE_DEVICE_DISCONNECTED = "Device disconnected"

STANDARD_FAILURES = frozenset(
    {
        FAILURE_MISSING,
        FAILURE_PERMISSION_DENIED,
        FAILURE_SANDBOX_RESTRICTED,
        FAILURE_TIMEOUT,
        FAILURE_DEVICE_DISCONNECTED,
    }
)


def quote_shell_path(path: str) -> str:
    """Return a single-quoted path safe for Android ``sh``."""
    if path is None:
        return "''"
    return "'" + str(path).replace("'", "'\\''") + "'"


def shell_find_command(
    path: str,
    *,
    file_type: str = "f",
    max_depth: Optional[int] = None,
    max_files: Optional[int] = None,
) -> str:
    """Build a bounded ``find`` command with a safely quoted starting path."""
    quoted = quote_shell_path(path)
    parts = [f"find {quoted}"]
    if max_depth is not None and max_depth > 0:
        parts.append(f"-maxdepth {int(max_depth)}")
    parts.append(f"-type {file_type} 2>/dev/null")
    command = " ".join(parts)
    if max_files is not None and max_files > 0:
        return f"{command} | head -n {int(max_files)}"
    return command


def shell_count_files_command(path: str, *, max_depth: Optional[int] = None) -> str:
    """Return a shell pipeline that counts files without transferring paths."""
    return f"{shell_find_command(path, max_depth=max_depth)} | wc -l"


def discovery_find_limits(path: str) -> Tuple[Optional[int], Optional[int]]:
    """Return ``(max_depth, max_files)`` tuned for pre-acquisition discovery."""
    leaf = Path((path or "").rstrip("/")).name
    if any(leaf.startswith(prefix) for prefix in FLAT_MEDIA_FOLDER_PREFIXES):
        return 1, None
    if leaf in {"Download", "Documents", "DCIM", "Pictures", "Movies", "Music"}:
        return 2, None
    return None, None


def collection_find_limits(path: str) -> Tuple[Optional[int], int]:
    """Return ``(max_depth, max_files)`` tuned for collector file listing."""
    max_depth, _ = discovery_find_limits(path)
    return max_depth, COLLECTION_FIND_MAX_FILES


def shell_path_exists_command(path: str) -> str:
    return f"[ -e {quote_shell_path(path)} ] && echo OK"


def shell_is_directory_command(path: str) -> str:
    return f"[ -d {quote_shell_path(path)} ] && echo OK"


def shell_du_command(path: str) -> str:
    return f"du -sk {quote_shell_path(path)} 2>/dev/null"


def is_sandbox_path(path: str) -> bool:
    normalized = (path or "").replace("\\", "/").rstrip("/")
    return normalized == "/data/data" or normalized.startswith("/data/data/")


def classify_adb_failure(exc: Exception, path: str = "") -> str:
    """Map an ADB exception to a standard diagnostics failure reason."""
    text = f"{exc} {getattr(exc, 'stderr', '')}".lower()
    if isinstance(exc, ADBTimeoutError):
        return FAILURE_TIMEOUT
    if any(token in text for token in ("no devices", "device not found", "device offline", "not found when")):
        return FAILURE_DEVICE_DISCONNECTED
    if is_sandbox_path(path):
        if isinstance(exc, ADBCommandError) and exc.returncode == 1:
            return FAILURE_SANDBOX_RESTRICTED
        if "permission" in text or "denied" in text or "inaccessible" in text:
            return FAILURE_SANDBOX_RESTRICTED
    if "permission denied" in text or ("denied" in text and "permission" in text):
        return FAILURE_PERMISSION_DENIED
    if any(token in text for token in ("no such file", "not found", "path missing")):
        return FAILURE_MISSING
    if isinstance(exc, ADBCommandError) and exc.returncode == 1 and is_sandbox_path(path):
        return FAILURE_SANDBOX_RESTRICTED
    return str(exc)


def normalize_failure_reason(reason: Optional[str], path: str = "") -> Optional[str]:
    """Normalize free-text reasons to standard diagnostics vocabulary."""
    if not reason:
        return reason
    lower = reason.lower()
    if lower in {item.lower() for item in STANDARD_FAILURES}:
        for item in STANDARD_FAILURES:
            if item.lower() == lower:
                return item
    if "sandbox" in lower or (is_sandbox_path(path) and ("permission" in lower or "denied" in lower)):
        return FAILURE_SANDBOX_RESTRICTED
    if "permission denied" in lower or ("denied" in lower and "permission" in lower):
        return FAILURE_PERMISSION_DENIED
    if "timeout" in lower or "timed out" in lower:
        return FAILURE_TIMEOUT
    if any(token in lower for token in ("device offline", "no devices", "device not found", "disconnected")):
        return FAILURE_DEVICE_DISCONNECTED
    if any(token in lower for token in ("missing", "no such file", "path missing", "not found")):
        return FAILURE_MISSING
    return reason


def run_shell_path_exists(run_adb: Callable[..., str], path: str, timeout: int) -> bool:
    try:
        output = (run_adb(["shell", shell_path_exists_command(path)], timeout=timeout) or "").strip()
        return output == "OK"
    except Exception:
        return False


def run_shell_count_files(
    run_adb: Callable[..., str],
    path: str,
    timeout: int,
    *,
    max_depth: Optional[int] = None,
) -> Tuple[int, Optional[str]]:
    """Count files under ``path`` without loading every filename into Python."""
    if is_sandbox_path(path):
        return 0, FAILURE_SANDBOX_RESTRICTED

    if not run_shell_path_exists(run_adb, path, timeout):
        return 0, FAILURE_MISSING

    try:
        output = run_adb(["shell", shell_count_files_command(path, max_depth=max_depth)], timeout=timeout) or ""
        count = int((output.strip().split() or ["0"])[0])
        return max(count, 0), None
    except ValueError:
        return 0, None
    except Exception as exc:
        return 0, classify_adb_failure(exc, path)


def run_shell_find_files(
    run_adb: Callable[..., str],
    path: str,
    timeout: int,
    *,
    allow_sandbox_access: bool = False,
    max_depth: Optional[int] = None,
    max_files: Optional[int] = None,
) -> Tuple[List[str], Optional[str]]:
    """List files under ``path``; return ``(files, failure_reason)``."""
    if is_sandbox_path(path) and not allow_sandbox_access:
        return [], FAILURE_SANDBOX_RESTRICTED

    if not run_shell_path_exists(run_adb, path, timeout):
        return [], FAILURE_MISSING

    depth = max_depth
    cap = max_files
    if depth is None and cap is None:
        depth, cap = collection_find_limits(path)

    try:
        output = run_adb(
            ["shell", shell_find_command(path, max_depth=depth, max_files=cap)],
            timeout=timeout,
        ) or ""
        files = [line.strip() for line in output.splitlines() if line.strip()]
        return files, None
    except Exception as exc:
        return [], classify_adb_failure(exc, path)


def log_level_for_failure(reason: Optional[str]) -> str:
    """Sandbox-restricted and missing paths are informational, not warnings."""
    if reason in {FAILURE_SANDBOX_RESTRICTED, FAILURE_MISSING}:
        return "INFO"
    return "WARNING"
