"""Phase 7.9.2 — Crash Diagnostics & Stability Framework."""

from core.debug.context import RuntimeContext, runtime_context
from core.debug.crash_handler import (
    SafeThreadPoolExecutor,
    build_crash_payload,
    install_crash_handlers,
    perform_stage_recovery,
    record_handled_exception,
    wrap_qthread_worker_run,
    write_crash_report,
)
from core.debug.emergency_save import write_emergency_state
from core.debug.heartbeat import HeartbeatWorker, heartbeat_registry
from core.debug.memory_monitor import memory_monitor
from core.debug.resume_info import build_resume_information, detect_crash_report, list_device_resume_candidates
from core.debug.safe_process import FailureResult, safe_adb_run, safe_call, safe_sqlite_execute, safe_subprocess_run
from core.debug.safe_ui import install_qt_exception_hook, safe_callback, safe_slot
from core.debug.watchdog import AcquisitionWatchdog, STAGE_NAMES, acquisition_watchdog

__all__ = [
    "AcquisitionWatchdog",
    "FailureResult",
    "HeartbeatWorker",
    "RuntimeContext",
    "STAGE_NAMES",
    "SafeThreadPoolExecutor",
    "acquisition_watchdog",
    "build_crash_payload",
    "build_resume_information",
    "detect_crash_report",
    "heartbeat_registry",
    "install_crash_handlers",
    "install_qt_exception_hook",
    "list_device_resume_candidates",
    "memory_monitor",
    "perform_stage_recovery",
    "record_handled_exception",
    "runtime_context",
    "safe_adb_run",
    "safe_callback",
    "safe_call",
    "safe_slot",
    "safe_sqlite_execute",
    "safe_subprocess_run",
    "wrap_qthread_worker_run",
    "write_crash_report",
    "write_emergency_state",
]
