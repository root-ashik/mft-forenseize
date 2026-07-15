"""Plan-driven acquisition progress (Phase 10.1)."""

from __future__ import annotations

from typing import Optional

from core.acquisition.progress_engine import PRODUCTION_STAGE_RANGES
from core.android.acquisition_planner import AcquisitionPlan


def _adb_band() -> tuple[int, int]:
    for name, start, end in PRODUCTION_STAGE_RANGES:
        if name == "adb_acquisition":
            return start, end
    return 15, 75


class PlanProgressCalculator:
    """Calculate overall percent from planned vs completed bytes/files."""

    def __init__(self, plan: AcquisitionPlan, *, stage_fraction: float = 0.0) -> None:
        self.plan = plan
        self._stage_fraction = max(0.0, min(1.0, stage_fraction))
        self._execute_start, self._execute_end = _adb_band()
        self.completed_files = 0
        self.completed_bytes = 0

    def update(self, *, files_done: int = 0, bytes_done: int = 0, stage_fraction: Optional[float] = None) -> int:
        self.completed_files = files_done
        self.completed_bytes = bytes_done
        if stage_fraction is not None:
            self._stage_fraction = max(0.0, min(1.0, stage_fraction))
        return self.percent()

    def percent(self) -> int:
        planned_files = max(self.plan.planned_files, 1)
        planned_bytes = max(self.plan.planned_bytes, 0)
        if planned_bytes > 0:
            fraction = min(1.0, self.completed_bytes / planned_bytes)
        else:
            fraction = min(1.0, self.completed_files / planned_files)
        fraction = max(fraction, self._stage_fraction)
        band = self._execute_end - self._execute_start
        return self._execute_start + int(band * fraction)

    def stage_percent(self) -> int:
        planned_files = max(self.plan.planned_files, 1)
        planned_bytes = max(self.plan.planned_bytes, 0)
        if planned_bytes > 0:
            return int(min(100, (self.completed_bytes / planned_bytes) * 100))
        return int(min(100, (self.completed_files / planned_files) * 100))
