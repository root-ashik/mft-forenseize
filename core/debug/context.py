"""Thread-safe runtime context for crash diagnostics and stability monitoring."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class RuntimeContext:
    """Mutable snapshot of what MFT-Pro is doing when a failure occurs."""

    case_number: str = ""
    device_id: str = ""
    case_path: Optional[Path] = None
    device_root: Optional[Path] = None
    current_stage: str = ""
    current_collector: str = ""
    current_application: str = ""
    current_artifact: str = ""
    current_file: str = ""
    current_adb_command: str = ""
    progress_percent: float = 0.0
    queue_length: int = 0
    bytes_transferred: int = 0
    evidence_count: int = 0
    parser_executing: str = ""
    timeline_status: str = ""
    trail_status: str = ""
    completed_stages: List[str] = field(default_factory=list)
    profile: str = ""
    acquisition_id: Optional[int] = None

    def snapshot(self) -> Dict[str, Any]:
        return {
            "case_number": self.case_number,
            "device_id": self.device_id,
            "case_path": str(self.case_path) if self.case_path else "",
            "device_root": str(self.device_root) if self.device_root else "",
            "current_stage": self.current_stage,
            "current_collector": self.current_collector,
            "current_application": self.current_application,
            "current_artifact": self.current_artifact,
            "current_file": self.current_file,
            "current_adb_command": self.current_adb_command,
            "progress_percent": self.progress_percent,
            "queue_length": self.queue_length,
            "bytes_transferred": self.bytes_transferred,
            "evidence_count": self.evidence_count,
            "parser_executing": self.parser_executing,
            "timeline_status": self.timeline_status,
            "trail_status": self.trail_status,
            "completed_stages": list(self.completed_stages),
            "profile": self.profile,
            "acquisition_id": self.acquisition_id,
        }


class RuntimeContextRegistry:
    """Process-wide registry with a re-entrant lock."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._context = RuntimeContext()
        self._recovery_callbacks: List[Any] = []

    @property
    def context(self) -> RuntimeContext:
        return self._context

    def update(self, **fields: Any) -> None:
        with self._lock:
            for key, value in fields.items():
                if hasattr(self._context, key):
                    setattr(self._context, key, value)

    def register_recovery_callback(self, callback) -> None:
        with self._lock:
            self._recovery_callbacks.append(callback)

    def run_recovery(self, exc_type, exc_value, exc_tb) -> None:
        with self._lock:
            callbacks = list(self._recovery_callbacks)
        for callback in callbacks:
            try:
                callback(exc_type, exc_value, exc_tb)
            except Exception:
                pass

    def bind_acquisition(
        self,
        *,
        case_number: str,
        device_id: str,
        case_path: Path,
        device_root: Path,
        profile: str = "",
        acquisition_id: Optional[int] = None,
    ) -> None:
        self.update(
            case_number=case_number,
            device_id=device_id,
            case_path=case_path,
            device_root=device_root,
            profile=profile,
            acquisition_id=acquisition_id,
        )

    def clear_acquisition(self) -> None:
        self.update(
            current_stage="",
            current_collector="",
            current_application="",
            current_artifact="",
            current_file="",
            current_adb_command="",
            parser_executing="",
            timeline_status="",
            trail_status="",
            queue_length=0,
        )


runtime_context = RuntimeContextRegistry()
