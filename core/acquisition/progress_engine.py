"""Production byte-weighted progress engine (Phase 8.3).

Maps pipeline stages to stable percent bands so the UI never stalls at a
fixed percentage or jumps from 18% to 100%.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

#: Inclusive (start, end) percent for each production pipeline stage.
PRODUCTION_STAGE_RANGES: Tuple[Tuple[str, int, int], ...] = (
    ("preparation", 0, 5),
    ("connector", 5, 15),
    ("adb_acquisition", 15, 75),
    ("hash", 75, 82),
    ("parser", 82, 90),
    ("timeline", 90, 95),
    ("reports", 95, 100),
)

# Legacy phase name mapping for gradual integration.
LEGACY_PHASE_MAP = {
    "detect_device": "preparation",
    "read_device_information": "preparation",
    "verify_adb_state": "preparation",
    "discover_storage": "preparation",
    "build_inventory": "preparation",
    "execute_acquisition": "adb_acquisition",
    "verify_hashes": "hash",
    "build_timeline": "timeline",
    "build_trails": "timeline",
    "finalize_case": "reports",
    "case_preparation": "preparation",
    "device_validation": "preparation",
    "evidence_registration": "hash",
    "connector": "connector",
    "parser": "parser",
    "reports": "reports",
}


@dataclass
class StageProgress:
    stage: str
    percent: int
    stage_percent: int
    message: str


class ProductionProgressEngine:
    """Convert stage + intra-stage fraction into overall acquisition percent."""

    def __init__(self) -> None:
        self._ranges = {name: (start, end) for name, start, end in PRODUCTION_STAGE_RANGES}
        self._current_stage = "preparation"
        self._stage_fraction = 0.0

    def set_stage(self, stage: str, *, fraction: float = 0.0) -> None:
        mapped = LEGACY_PHASE_MAP.get(stage, stage)
        self._current_stage = mapped if mapped in self._ranges else stage
        self._stage_fraction = max(0.0, min(1.0, fraction))

    def update(self, *, fraction: Optional[float] = None, stage: Optional[str] = None) -> int:
        if stage is not None:
            self.set_stage(stage, fraction=fraction or self._stage_fraction)
        elif fraction is not None:
            self._stage_fraction = max(0.0, min(1.0, fraction))
        return self.percent()

    def percent(self) -> int:
        start, end = self._ranges.get(self._current_stage, (0, 100))
        value = start + (end - start) * self._stage_fraction
        return max(0, min(100, int(value)))

    def stage_percent(self) -> int:
        return int(self._stage_fraction * 100)

    def build(
        self,
        stage: str,
        message: str,
        *,
        fraction: float = 0.0,
        bytes_done: int = 0,
        bytes_total: int = 0,
        files_done: int = 0,
        files_total: int = 0,
    ) -> StageProgress:
        mapped = LEGACY_PHASE_MAP.get(stage, stage)
        if bytes_total > 0:
            fraction = bytes_done / bytes_total
        elif files_total > 0:
            fraction = files_done / files_total
        self.set_stage(mapped, fraction=fraction)
        return StageProgress(
            stage=mapped,
            percent=self.percent(),
            stage_percent=self.stage_percent(),
            message=message,
        )
