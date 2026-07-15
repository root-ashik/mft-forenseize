"""Acquisition Engine 3.0 pipeline phases and unified progress mapping (Phase 7.6).

Maps every step of the full acquisition pipeline to a continuous 0–100%
progress scale so the UI never jumps between coarse fixed stage buckets.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

#: Ordered pipeline phases with inclusive (start, end) percent ranges.
#: Phase 8.3 production bands — preparation 0–5%, connector 5–15%,
#: ADB 15–75%, hash 75–82%, parser 82–90%, timeline 90–95%, reports 95–100%.
PIPELINE_PHASE_RANGES: Tuple[Tuple[str, int, int], ...] = (
    ("detect_device", 0, 2),
    ("read_device_information", 2, 4),
    ("verify_adb_state", 4, 5),
    ("discover_storage", 4, 5),
    ("build_inventory", 4, 5),
    ("connector", 5, 15),
    ("execute_acquisition", 15, 75),
    ("verify_hashes", 75, 82),
    ("build_timeline", 90, 95),
    ("build_trails", 90, 95),
    ("parser", 82, 90),
    ("finalize_case", 95, 100),
)


@dataclass
class PipelineProgress:
    phase: str
    percent: int
    message: str
    files_done: int = 0
    files_total: int = 0
    bytes_done: int = 0
    bytes_total: int = 0
    folders_discovered: int = 0
    speed_bytes_per_sec: float = 0.0
    eta_seconds: Optional[float] = None
    current_collector: str = ""
    current_file: str = ""
    current_stage: str = ""
    current_application: str = ""
    current_artifact: str = ""
    elapsed_seconds: float = 0.0
    stage_percent: int = 0
    overall_stage: str = ""
    last_completed_collector: str = ""

    def as_dict(self):
        return {
            "phase": self.phase,
            "percent": self.percent,
            "message": self.message,
            "files_done": self.files_done,
            "files_total": self.files_total,
            "bytes_done": self.bytes_done,
            "bytes_total": self.bytes_total,
            "folders_discovered": self.folders_discovered,
            "speed_bytes_per_sec": self.speed_bytes_per_sec,
            "eta_seconds": self.eta_seconds,
            "current_collector": self.current_collector,
            "current_file": self.current_file,
            "current_stage": self.current_stage,
            "current_application": self.current_application,
            "current_artifact": self.current_artifact,
            "elapsed_seconds": self.elapsed_seconds,
            "stage_percent": self.stage_percent,
            "overall_stage": self.overall_stage,
            "last_completed_collector": self.last_completed_collector,
        }


class PipelineProgressCalculator:
    """Convert phase + intra-phase fraction into a single 0–100 percent."""

    def __init__(self) -> None:
        self._ranges = {name: (start, end) for name, start, end in PIPELINE_PHASE_RANGES}

    def phase_percent(self, phase: str, fraction: float = 0.0) -> int:
        start, end = self._ranges.get(phase, (0, 100))
        fraction = max(0.0, min(1.0, fraction))
        return int(start + (end - start) * fraction)

    def build(
        self,
        phase: str,
        message: str,
        *,
        fraction: float = 0.0,
        files_done: int = 0,
        files_total: int = 0,
        bytes_done: int = 0,
        bytes_total: int = 0,
        folders_discovered: int = 0,
        speed_bytes_per_sec: float = 0.0,
        eta_seconds: Optional[float] = None,
        current_collector: str = "",
        current_file: str = "",
        current_stage: str = "",
        current_application: str = "",
        current_artifact: str = "",
        elapsed_seconds: float = 0.0,
    ) -> PipelineProgress:
        percent = self.phase_percent(phase, fraction)
        if phase == "execute_acquisition" and bytes_total > 0:
            percent = self.phase_percent(phase, bytes_done / bytes_total)
        elif phase == "execute_acquisition" and files_total > 0:
            percent = self.phase_percent(phase, files_done / files_total)
        return PipelineProgress(
            phase=phase,
            percent=max(0, min(100, percent)),
            message=message,
            files_done=files_done,
            files_total=files_total,
            bytes_done=bytes_done,
            bytes_total=bytes_total,
            folders_discovered=folders_discovered,
            speed_bytes_per_sec=speed_bytes_per_sec,
            eta_seconds=eta_seconds,
            current_collector=current_collector,
            current_file=current_file,
            current_stage=current_stage or current_collector,
            current_application=current_application or current_collector,
            current_artifact=current_artifact,
            elapsed_seconds=elapsed_seconds,
        )
