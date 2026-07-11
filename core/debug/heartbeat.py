"""Worker thread heartbeat monitoring."""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Dict, List, Optional

HEARTBEAT_INTERVAL_SECONDS = 2.0
STALE_THRESHOLD_SECONDS = 6.0


class HeartbeatWorker:
    """Register a worker and ping periodically from its thread."""

    def __init__(
        self,
        name: str,
        *,
        device_root: Optional[Path] = None,
        interval: float = HEARTBEAT_INTERVAL_SECONDS,
    ) -> None:
        self.name = name
        self.device_root = device_root
        self.interval = interval
        self._last_activity = perf_counter()
        self._last_file = ""
        self._started_at = perf_counter()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        heartbeat_registry.register(self)

    def touch(self, *, last_file: str = "", activity: str = "") -> None:
        self._last_activity = perf_counter()
        if last_file:
            self._last_file = last_file
        if activity:
            self._last_activity_detail = activity
        else:
            self._last_activity_detail = getattr(self, "_last_activity_detail", "")

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name=f"heartbeat-{self.name}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        heartbeat_registry.unregister(self)

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            heartbeat_registry.record_ping(self)
            heartbeat_registry.check_stale(self.device_root)

    def snapshot(self) -> Dict[str, Any]:
        elapsed = round(perf_counter() - self._started_at, 3)
        since = round(perf_counter() - self._last_activity, 3)
        return {
            "worker": self.name,
            "last_file": self._last_file,
            "last_activity": getattr(self, "_last_activity_detail", ""),
            "elapsed_seconds": elapsed,
            "seconds_since_heartbeat": since,
            "timestamp": datetime.now().isoformat(),
        }


class HeartbeatRegistry:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._workers: Dict[str, HeartbeatWorker] = {}
        self._stale_events: List[Dict[str, Any]] = []

    def register(self, worker: HeartbeatWorker) -> None:
        with self._lock:
            self._workers[worker.name] = worker

    def unregister(self, worker: HeartbeatWorker) -> None:
        with self._lock:
            self._workers.pop(worker.name, None)

    def record_ping(self, worker: HeartbeatWorker) -> None:
        with self._lock:
            self._workers[worker.name] = worker

    def check_stale(self, device_root: Optional[Path]) -> None:
        with self._lock:
            now = perf_counter()
            for worker in self._workers.values():
                since = now - worker._last_activity
                if since > STALE_THRESHOLD_SECONDS:
                    event = worker.snapshot()
                    event["status"] = "stale"
                    self._stale_events.append(event)
        if device_root is not None:
            self._persist(device_root)

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "workers": [worker.snapshot() for worker in self._workers.values()],
                "stale_events": list(self._stale_events[-50:]),
                "updated_at": datetime.now().isoformat(),
            }

    def _persist(self, device_root: Path) -> None:
        try:
            path = device_root / "logs" / "heartbeat.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("w", encoding="utf-8") as handle:
                json.dump(self.snapshot(), handle, indent=2)
        except Exception:
            pass


heartbeat_registry = HeartbeatRegistry()
