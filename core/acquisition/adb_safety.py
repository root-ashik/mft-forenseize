"""ADB safety layer for production acquisition (Phase 10.0).

Caps command timeouts, logs every invocation, and never retries indefinitely.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Callable, Dict, List, Optional, Union

from core.acquisition.collector_trace import collector_trace
from core.utils.exceptions import ADBCommandError, ADBTimeoutError

# Phase 10.0: maximum seconds for any acquisition ADB command.
PRODUCTION_MAX_ADB_TIMEOUT = 15
ADB_LOG_FILENAME = "adb_command_log.jsonl"
MAX_ADB_RETRIES = 0


def cap_adb_timeout(requested: Optional[int], *, maximum: int = PRODUCTION_MAX_ADB_TIMEOUT) -> int:
    """Clamp requested timeout to the production maximum."""
    if requested is None or requested <= 0:
        return maximum
    return min(int(requested), maximum)


class ADBCommandLogger:
    """Append-only JSONL log of every ADB command during acquisition."""

    def __init__(self, device_root: Optional[Path] = None) -> None:
        self._device_root = device_root
        self._lock = threading.RLock()
        self._entries: List[Dict[str, Any]] = []

    def bind(self, device_root: Path) -> None:
        with self._lock:
            self._device_root = device_root

    def record(
        self,
        *,
        command: str,
        start_ts: str,
        finish_ts: str,
        duration_seconds: float,
        exit_code: Any,
        stdout: str = "",
        stderr: str = "",
        timed_out: bool = False,
        thread: str = "",
        event: str = "end",
        collector: str = "",
    ) -> None:
        entry = {
            "event": event,
            "command": command,
            "collector": collector,
            "start": start_ts,
            "finish": finish_ts,
            "duration_seconds": round(duration_seconds, 3),
            "exit_code": exit_code,
            "stdout_length": len(stdout or ""),
            "stderr": (stderr or "")[:2000],
            "stdout_preview": (stdout or "")[:500],
            "timed_out": timed_out,
            "thread": thread or threading.current_thread().name,
        }
        with self._lock:
            self._entries.append(entry)
            self._persist(entry)

    def recent(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._entries[-limit:])

    def last_command(self) -> str:
        with self._lock:
            if not self._entries:
                return ""
            return str(self._entries[-1].get("command") or "")

    def _persist(self, entry: Dict[str, Any]) -> None:
        if self._device_root is None:
            return
        path = self._device_root / "logs" / ADB_LOG_FILENAME
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry) + "\n")
        except Exception:
            pass


adb_command_logger = ADBCommandLogger()


def _is_path_probe_command(command_text: str) -> bool:
    return "&& echo OK" in command_text and ("[ -e " in command_text or "[ -d " in command_text)


def _is_expected_path_probe_failure(command_text: str, exit_code: Any) -> bool:
    """Missing paths during discovery are normal — not acquisition errors."""
    if exit_code not in (1, "1"):
        return False
    return "&& echo OK" in command_text and ("[ -e " in command_text or "[ -d " in command_text)


def run_adb_with_safety(
    adb_manager: Any,
    command: Union[str, List[Any]],
    *,
    timeout: Optional[int] = None,
    diagnostic: Optional[Callable[..., str]] = None,
    maximum_timeout: int = PRODUCTION_MAX_ADB_TIMEOUT,
    trace_adb: bool = True,
) -> str:
    """Execute ADB with capped timeout, full logging, and no silent hangs."""
    command_text = command if isinstance(command, str) else " ".join(str(part) for part in command)
    effective_timeout = cap_adb_timeout(timeout, maximum=maximum_timeout)
    start_ts = datetime.now().isoformat()
    start = perf_counter()
    thread_name = threading.current_thread().name

    _diag = diagnostic or (lambda *args, **kwargs: "")
    if not _is_path_probe_command(command_text):
        _diag("ADB START", f"timeout={effective_timeout}s thread={thread_name}: {command_text}")
    if trace_adb:
        collector_trace.record_adb_start(command_text)

    stdout = ""
    stderr = ""
    exit_code: Any = 0
    timed_out = False

    try:
        stdout = adb_manager.run_adb(command, timeout=effective_timeout) or ""
        exit_code = 0
    except ADBTimeoutError as exc:
        timed_out = True
        exit_code = "timeout"
        stderr = str(exc)
        duration = perf_counter() - start
        adb_command_logger.record(
            command=command_text,
            start_ts=start_ts,
            finish_ts=datetime.now().isoformat(),
            duration_seconds=duration,
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            timed_out=True,
            thread=thread_name,
            event="end",
        )
        if trace_adb:
            collector_trace.record_adb_end(command_text, duration_seconds=duration, exit_code=exit_code, timed_out=True)
        _diag("ADB TIMEOUT", f"after {duration:.2f}s timeout={effective_timeout}s: {command_text}")
        raise
    except ADBCommandError as exc:
        exit_code = getattr(exc, "returncode", "error")
        stderr = getattr(exc, "stderr", str(exc)) or str(exc)
        duration = perf_counter() - start
        entry_kwargs = dict(
            command=command_text,
            start_ts=start_ts,
            finish_ts=datetime.now().isoformat(),
            duration_seconds=duration,
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            timed_out=False,
            thread=thread_name,
            event="end",
        )
        adb_command_logger.record(**entry_kwargs)
        if trace_adb:
            collector_trace.record_adb_end(command_text, duration_seconds=duration, exit_code=exit_code)
        if _is_expected_path_probe_failure(command_text, exit_code):
            _diag("ADB END", f"after {duration:.2f}s path unavailable: {command_text}")
        else:
            _diag("ADB ERROR", f"after {duration:.2f}s exit={exit_code}: {command_text} :: {stderr}")
        raise
    except Exception as exc:
        exit_code = "error"
        stderr = str(exc)
        duration = perf_counter() - start
        adb_command_logger.record(
            command=command_text,
            start_ts=start_ts,
            finish_ts=datetime.now().isoformat(),
            duration_seconds=duration,
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            timed_out=False,
            thread=thread_name,
            event="end",
        )
        if trace_adb:
            collector_trace.record_adb_end(command_text, duration_seconds=duration, exit_code=exit_code)
        _diag("ADB ERROR", f"after {duration:.2f}s: {command_text} :: {exc}")
        raise

    duration = perf_counter() - start
    adb_command_logger.record(
        command=command_text,
        start_ts=start_ts,
        finish_ts=datetime.now().isoformat(),
        duration_seconds=duration,
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        timed_out=False,
        thread=thread_name,
        event="end",
    )
    if trace_adb:
        collector_trace.record_adb_end(command_text, duration_seconds=duration, exit_code=exit_code)
    _diag("ADB END", f"after {duration:.2f}s output_length={len(stdout)}: {command_text}")
    return stdout
