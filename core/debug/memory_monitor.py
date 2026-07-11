"""Periodic memory and resource monitoring during acquisition."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Dict, List, Optional

from core.debug.context import runtime_context
from core.debug.heartbeat import heartbeat_registry

MONITOR_INTERVAL_SECONDS = 5.0
MONITOR_FILENAME = "memory_monitor.json"


def _memory_snapshot() -> Dict[str, Any]:
    payload: Dict[str, Any] = {}
    try:
        import psutil

        process = psutil.Process()
        mem = process.memory_info()
        payload["ram_bytes"] = mem.rss
        payload["virtual_memory_bytes"] = mem.vms
        payload["cpu_percent"] = process.cpu_percent(interval=None)
        payload["open_files"] = len(process.open_files())
    except Exception:
        payload["ram_bytes"] = 0
        payload["virtual_memory_bytes"] = 0
        payload["cpu_percent"] = 0.0
        payload["open_files"] = 0
    return payload


def _count_sqlite_connections(db_path: Optional[str]) -> int:
    if not db_path:
        return 0
    try:
        conn = sqlite3.connect(db_path)
        conn.close()
        return 1
    except Exception:
        return 0


class MemoryMonitor:
    """Background sampler writing periodic resource snapshots."""

    def __init__(self, interval: float = MONITOR_INTERVAL_SECONDS) -> None:
        self.interval = interval
        self._device_root: Optional[Path] = None
        self._db_path: Optional[str] = None
        self._samples: List[Dict[str, Any]] = []
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._started_at = perf_counter()

    def start(self, *, device_root: Path, db_path: Optional[str] = None) -> None:
        self._device_root = device_root
        self._db_path = db_path
        self._stop.clear()
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="memory-monitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def sample_once(self) -> Dict[str, Any]:
        ctx = runtime_context.context
        sample = {
            "timestamp": datetime.now().isoformat(),
            **_memory_snapshot(),
            "open_sqlite_connections": _count_sqlite_connections(self._db_path),
            "queued_files": ctx.queue_length,
            "current_collector": ctx.current_collector,
            "current_parser": ctx.parser_executing,
            "progress_percent": ctx.progress_percent,
            "bytes_transferred": ctx.bytes_transferred,
            "evidence_count": ctx.evidence_count,
        }
        self._samples.append(sample)
        if len(self._samples) > 500:
            self._samples = self._samples[-500:]
        self._persist()
        return sample

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.sample_once()
            except Exception:
                pass

    def _persist(self) -> None:
        if self._device_root is None:
            return
        try:
            path = self._device_root / "logs" / MONITOR_FILENAME
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "samples": self._samples[-120:],
                "heartbeat": heartbeat_registry.snapshot(),
                "updated_at": datetime.now().isoformat(),
            }
            with path.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
        except Exception:
            pass

    def snapshot(self) -> Dict[str, Any]:
        return {
            "samples": list(self._samples[-20:]),
            "elapsed_seconds": round(perf_counter() - self._started_at, 3),
        }


memory_monitor = MemoryMonitor()
