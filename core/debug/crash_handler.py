"""Global crash handler — no uncaught exception should terminate silently."""

from __future__ import annotations

import json
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Type

from core.debug.context import runtime_context
from core.debug.heartbeat import heartbeat_registry
from core.debug.memory_monitor import memory_monitor
from core.debug.watchdog import acquisition_watchdog
from core.utils.logger import get_logger

logger = get_logger(__name__)

_original_excepthook = sys.excepthook
_original_threading_excepthook = getattr(threading, "excepthook", None)
_handled_exceptions: List[Dict[str, Any]] = []
_installed = False


def _active_threads() -> List[str]:
    return [f"{thread.name} (daemon={thread.daemon})" for thread in threading.enumerate()]


def _system_metrics() -> Dict[str, Any]:
    try:
        sample = memory_monitor.sample_once()
        return sample
    except Exception:
        return {}


def build_crash_payload(
    exc_type: Type[BaseException],
    exc_value: BaseException,
    exc_tb,
    *,
    origin: str = "uncaught",
) -> Dict[str, Any]:
    tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    ctx = runtime_context.context.snapshot()
    return {
        "timestamp": datetime.now().isoformat(),
        "origin": origin,
        "exception_type": exc_type.__name__,
        "exception_message": str(exc_value),
        "traceback": tb_text,
        "current_acquisition_stage": ctx.get("current_stage", ""),
        "current_collector": ctx.get("current_collector", ""),
        "current_application": ctx.get("current_application", ""),
        "current_artifact": ctx.get("current_artifact", ""),
        "current_adb_command": ctx.get("current_adb_command", ""),
        "current_file": ctx.get("current_file", ""),
        "progress_percent": ctx.get("progress_percent", 0),
        "queue_length": ctx.get("queue_length", 0),
        "active_threads": _active_threads(),
        "memory_usage": _system_metrics(),
        "parser_executing": ctx.get("parser_executing", ""),
        "timeline_status": ctx.get("timeline_status", ""),
        "trail_status": ctx.get("trail_status", ""),
        "watchdog": acquisition_watchdog.snapshot(),
        "heartbeat": heartbeat_registry.snapshot(),
        "completed_stages": ctx.get("completed_stages", []),
        "case_number": ctx.get("case_number", ""),
        "device_id": ctx.get("device_id", ""),
    }


def _resolve_logs_dir() -> Path:
    ctx = runtime_context.context
    if ctx.device_root is not None:
        return ctx.device_root / "logs"
    if ctx.case_path is not None:
        return ctx.case_path / "logs"
    return Path("logs")


def write_crash_report(payload: Dict[str, Any]) -> Tuple[Optional[Path], Optional[Path]]:
    logs_dir = _resolve_logs_dir()
    logs_dir.mkdir(parents=True, exist_ok=True)
    json_path = logs_dir / "crash_report.json"
    txt_path = logs_dir / "traceback.txt"
    try:
        with json_path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
        txt_path.write_text(payload.get("traceback", ""), encoding="utf-8")
        logger.critical("Crash report written to %s", json_path)
        return json_path, txt_path
    except Exception as exc:
        logger.critical("Failed to write crash report: %s", exc)
        return None, None


def perform_stage_recovery(exc_type, exc_value, exc_tb) -> None:
    """Flush partial results and preserve evidence on crash."""
    ctx = runtime_context.context
    try:
        acquisition_watchdog.flush_on_crash()
    except Exception:
        pass
    try:
        memory_monitor.stop()
    except Exception:
        pass
    runtime_context.run_recovery(exc_type, exc_value, exc_tb)
    if ctx.device_root is not None:
        try:
            from core.debug.emergency_save import emergency_state_path
            from core.acquisition.state import AcquisitionState

            state = AcquisitionState.load(emergency_state_path(ctx.device_root))
            if state is not None:
                state.mark_stage(ctx.current_stage or "unknown", "error")
                state.save(emergency_state_path(ctx.device_root))
        except Exception:
            pass


def _global_excepthook(exc_type, exc_value, exc_tb) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        if _original_excepthook:
            _original_excepthook(exc_type, exc_value, exc_tb)
        return
    payload = build_crash_payload(exc_type, exc_value, exc_tb, origin="sys.excepthook")
    write_crash_report(payload)
    perform_stage_recovery(exc_type, exc_value, exc_tb)
    logger.critical("Uncaught exception: %s", payload["exception_message"], exc_info=(exc_type, exc_value, exc_tb))
    if _original_excepthook:
        _original_excepthook(exc_type, exc_value, exc_tb)


def _threading_excepthook(args) -> None:  # noqa: ANN001
    payload = build_crash_payload(args.exc_type, args.exc_value, args.exc_traceback, origin="threading.excepthook")
    write_crash_report(payload)
    perform_stage_recovery(args.exc_type, args.exc_value, args.exc_traceback)
    logger.critical("Thread exception in %s: %s", getattr(args, "thread", None), payload["exception_message"])
    if _original_threading_excepthook:
        _original_threading_excepthook(args)


class SafeThreadPoolExecutor(ThreadPoolExecutor):
    """Thread pool executor that records worker exceptions instead of losing them."""

    def submit(self, fn, /, *args, **kwargs):  # noqa: ANN001
        def wrapped(*a, **kw):
            try:
                return fn(*a, **kw)
            except Exception as exc:
                record_handled_exception(exc, origin="concurrent.futures")
                raise

        return super().submit(wrapped, *args, **kwargs)


def record_handled_exception(exc: BaseException, *, origin: str = "handled") -> None:
    payload = build_crash_payload(type(exc), exc, exc.__traceback__, origin=origin)
    _handled_exceptions.append(payload)
    write_crash_report(payload)


def install_crash_handlers() -> None:
    global _installed
    if _installed:
        return
    sys.excepthook = _global_excepthook
    if hasattr(threading, "excepthook"):
        threading.excepthook = _threading_excepthook
    _installed = True
    logger.info("Crash diagnostics handlers installed")


def wrap_qthread_worker_run(worker, run_method_name: str = "run") -> None:
    """Wrap a QObject worker's run method so exceptions are recorded and emitted safely."""
    original = getattr(worker, run_method_name)

    def wrapped_run(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        except Exception as exc:
            record_handled_exception(exc, origin=f"qthread:{worker.__class__.__name__}")
            if hasattr(worker, "failed"):
                try:
                    worker.failed.emit(str(exc))
                except Exception:
                    pass
            return None

    setattr(worker, run_method_name, wrapped_run)
