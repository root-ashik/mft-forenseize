"""Collector execution trace (Phase 10.1.4).

Logs ENTER/EXIT for every collector, START/END for every ADB command,
emits progress every second while a collector runs, and records stalls
when no meaningful activity occurs for 15 seconds.
"""

from __future__ import annotations

import json
import sys
import threading
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Callable, Dict, List, Optional

from core.utils.logger import get_logger

logger = get_logger(__name__)

TRACE_FILENAME = "collector_trace.json"
PROGRESS_INTERVAL_SECONDS = 1.0
STALL_THRESHOLD_SECONDS = 15.0


@dataclass
class CollectorRecord:
    name: str
    label: str
    status: str = "running"
    entered_at: str = ""
    exited_at: str = ""
    elapsed_seconds: float = 0.0
    thread: str = ""
    thread_id: int = 0
    enter_perf: float = 0.0
    adb_command_count: int = 0
    progress_ticks: int = 0
    stalls: List[Dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "status": self.status,
            "entered_at": self.entered_at,
            "exited_at": self.exited_at,
            "elapsed_seconds": round(self.elapsed_seconds, 3),
            "thread": self.thread,
            "thread_id": self.thread_id,
            "adb_command_count": self.adb_command_count,
            "progress_ticks": self.progress_ticks,
            "stalls": list(self.stalls),
        }


class CollectorExecutionTracer:
    """Track per-collector execution, ADB commands, progress ticks, and stalls."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._device_root: Optional[Path] = None
        self._collectors: List[CollectorRecord] = []
        self._current: Optional[CollectorRecord] = None
        self._last_completed_collector: str = ""
        self._last_completed_label: str = ""
        self._last_activity_time = perf_counter()
        self._run_started_at = perf_counter()
        self._progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None
        self._ticker_thread: Optional[threading.Thread] = None
        self._ticker_stop = threading.Event()
        self._active_collectors = 0
        self._adb_log: List[Dict[str, Any]] = []
        self._stall_events: List[Dict[str, Any]] = []
        self._current_artifact: str = ""
        self._current_file: str = ""
        self._last_stall_recorded_at = 0.0

    def bind(
        self,
        device_root: Path,
        *,
        progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        with self._lock:
            self._device_root = device_root
            self._progress_callback = progress_callback
            self._run_started_at = perf_counter()
            self._last_activity_time = perf_counter()

    def enter_collector(self, name: str, label: str) -> None:
        with self._lock:
            thread = threading.current_thread()
            record = CollectorRecord(
                name=name,
                label=label,
                entered_at=datetime.now().isoformat(),
                thread=thread.name,
                thread_id=thread.ident or 0,
                enter_perf=perf_counter(),
            )
            self._current = record
            self._collectors.append(record)
            self._active_collectors += 1
            self._last_activity_time = perf_counter()
            self._last_stall_recorded_at = 0.0
        logger.info("COLLECTOR ENTER: %s (%s) thread=%s", name, label, thread.name)
        self._ensure_ticker()

    def exit_collector(self, name: str, *, status: str = "success") -> None:
        with self._lock:
            record = self._current if self._current and self._current.name == name else None
            if record is None:
                for candidate in reversed(self._collectors):
                    if candidate.name == name and not candidate.exited_at:
                        record = candidate
                        break
            if record is not None:
                record.status = status
                record.exited_at = datetime.now().isoformat()
                record.elapsed_seconds = perf_counter() - record.enter_perf
                self._last_completed_collector = record.name
                self._last_completed_label = record.label
            if self._current and self._current.name == name:
                self._current = None
            self._active_collectors = max(0, self._active_collectors - 1)
            self._last_activity_time = perf_counter()
        logger.info("COLLECTOR EXIT: %s status=%s", name, status)
        if self._active_collectors == 0:
            self._stop_ticker()

    def touch_activity(
        self,
        *,
        artifact: str = "",
        file_path: str = "",
        message: str = "",
    ) -> None:
        with self._lock:
            self._last_activity_time = perf_counter()
            if artifact:
                self._current_artifact = artifact
            if file_path:
                self._current_file = file_path
            if message and not artifact:
                self._current_artifact = message

    def record_adb_start(self, command: str) -> None:
        entry = {
            "event": "start",
            "command": command,
            "timestamp": datetime.now().isoformat(),
            "thread": threading.current_thread().name,
            "collector": self._current_collector_name(),
        }
        with self._lock:
            self._adb_log.append(entry)
            if len(self._adb_log) > 500:
                self._adb_log = self._adb_log[-500:]
        logger.info("ADB START: %s [collector=%s]", command, entry["collector"])

    def record_adb_end(
        self,
        command: str,
        *,
        duration_seconds: float,
        exit_code: Any = 0,
        timed_out: bool = False,
    ) -> None:
        entry = {
            "event": "end",
            "command": command,
            "timestamp": datetime.now().isoformat(),
            "duration_seconds": round(duration_seconds, 3),
            "exit_code": exit_code,
            "timed_out": timed_out,
            "thread": threading.current_thread().name,
            "collector": self._current_collector_name(),
        }
        with self._lock:
            self._adb_log.append(entry)
            if len(self._adb_log) > 500:
                self._adb_log = self._adb_log[-500:]
            if self._current is not None:
                self._current.adb_command_count += 1
            self._last_activity_time = perf_counter()
        logger.info(
            "ADB END: %s (%.3fs) exit=%s [collector=%s]",
            command,
            duration_seconds,
            exit_code,
            entry["collector"],
        )

    def live_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            current = self._current
            elapsed = round(perf_counter() - self._run_started_at, 1)
            collector_elapsed = 0.0
            if current:
                collector_elapsed = round(perf_counter() - current.enter_perf, 1)
            return {
                "current_collector": current.label if current else "",
                "current_collector_name": current.name if current else "",
                "current_artifact": self._current_artifact,
                "current_file": self._current_file,
                "last_completed_collector": self._last_completed_label or self._last_completed_collector,
                "elapsed_seconds": elapsed,
                "collector_elapsed_seconds": collector_elapsed,
                "current_adb_command": self._current_adb_command(),
            }

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "started_at": datetime.fromtimestamp(self._run_started_at).isoformat(),
                "completed_at": datetime.now().isoformat(),
                "total_elapsed_seconds": round(perf_counter() - self._run_started_at, 3),
                "last_completed_collector": self._last_completed_label or self._last_completed_collector,
                "collectors": [record.as_dict() for record in self._collectors],
                "stall_events": list(self._stall_events),
                "recent_adb_commands": list(self._adb_log[-100:]),
                "live": self.live_snapshot(),
            }

    def write(self, device_root: Optional[Path] = None) -> Path:
        root = device_root or self._device_root
        if root is None:
            raise ValueError("device_root required to write collector trace")
        path = Path(root) / TRACE_FILENAME
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.snapshot(), indent=2), encoding="utf-8")
        return path

    def _current_collector_name(self) -> str:
        return self._current.name if self._current else ""

    def _current_adb_command(self) -> str:
        for entry in reversed(self._adb_log):
            if entry.get("event") == "start":
                return str(entry.get("command") or "")
        return ""

    def _ensure_ticker(self) -> None:
        if self._ticker_thread and self._ticker_thread.is_alive():
            return
        self._ticker_stop.clear()
        self._ticker_thread = threading.Thread(
            target=self._progress_ticker,
            name="collector-trace-ticker",
            daemon=True,
        )
        self._ticker_thread.start()

    def _stop_ticker(self) -> None:
        self._ticker_stop.set()

    def _progress_ticker(self) -> None:
        while not self._ticker_stop.wait(PROGRESS_INTERVAL_SECONDS):
            payload: Optional[Dict[str, Any]] = None
            stall_detected = False
            with self._lock:
                if self._active_collectors <= 0:
                    continue
                if self._current is not None:
                    self._current.progress_ticks += 1
                snapshot = self.live_snapshot()
                snapshot["tick"] = True
                payload = snapshot
                idle = perf_counter() - self._last_activity_time
                if idle >= STALL_THRESHOLD_SECONDS:
                    stall_detected = True

            if payload and self._progress_callback:
                try:
                    self._progress_callback(payload)
                except Exception:
                    pass

            if stall_detected:
                self._record_stall()

    def _record_stall(self) -> None:
        with self._lock:
            now = perf_counter()
            if now - self._last_stall_recorded_at < STALL_THRESHOLD_SECONDS:
                return
            self._last_stall_recorded_at = now
            current = self._current
            collector_name = current.name if current else ""
            collector_label = current.label if current else ""
            thread_id = current.thread_id if current else 0
            adb_command = self._current_adb_command()
            stack = self._dump_thread_stack(thread_id)
            event = {
                "timestamp": datetime.now().isoformat(),
                "collector": collector_name,
                "collector_label": collector_label,
                "current_adb_command": adb_command,
                "current_artifact": self._current_artifact,
                "current_file": self._current_file,
                "idle_seconds": round(now - self._last_activity_time, 1),
                "thread": current.thread if current else "",
                "thread_id": thread_id,
                "stack": stack,
            }
            self._stall_events.append(event)
            if current is not None:
                current.stalls.append(
                    {
                        "timestamp": event["timestamp"],
                        "idle_seconds": event["idle_seconds"],
                        "adb_command": adb_command,
                    }
                )
        logger.warning(
            "COLLECTOR STALL: %s idle=%.1fs adb=%s",
            collector_label or collector_name,
            event["idle_seconds"],
            adb_command,
        )
        for line in stack[-12:]:
            logger.warning("  %s", line.rstrip())
        if self._device_root is not None:
            try:
                self.write(self._device_root)
            except Exception:
                pass

    @staticmethod
    def _dump_thread_stack(thread_id: int) -> List[str]:
        if not thread_id:
            return []
        frames = sys._current_frames()
        frame = frames.get(thread_id)
        if frame is None:
            return [f"No stack available for thread id {thread_id}"]
        return traceback.format_stack(frame)


collector_trace = CollectorExecutionTracer()


def write_collector_trace(device_root: Path | str) -> Path:
    return collector_trace.write(Path(device_root))
