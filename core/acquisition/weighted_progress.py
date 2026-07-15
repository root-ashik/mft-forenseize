"""Weighted acquisition progress for smooth UI updates (Phase 7.9)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple


from core.acquisition.progress_engine import PRODUCTION_STAGE_RANGES


def _adb_band() -> tuple[int, int]:
    for name, start, end in PRODUCTION_STAGE_RANGES:
        if name == "adb_acquisition":
            return start, end
    return 15, 75


class WeightedProgressCalculator:
    """Map stage-level byte/file weights into a smooth execute-acquisition band."""

    def __init__(self, discovery_summary: Optional[Dict[str, Any]] = None) -> None:
        self._stage_weights: Dict[str, float] = {}
        self._total_weight = 0.0
        self._completed_weight = 0.0
        self._current_stage: str = ""
        self._intra_fraction = 0.0
        self.EXECUTE_START, self.EXECUTE_END = _adb_band()

        if discovery_summary:
            for stage, info in discovery_summary.items():
                if not isinstance(info, dict):
                    continue
                weight = float(info.get("estimated_size_bytes") or info.get("file_count") or 1)
                self._stage_weights[stage] = max(weight, 1.0)
            self._total_weight = sum(self._stage_weights.values()) or 1.0

    def begin_stage(self, stage_name: str) -> None:
        self._current_stage = stage_name
        self._intra_fraction = 0.0

    def complete_stage(self, stage_name: str) -> None:
        weight = self._stage_weights.get(stage_name, 1.0)
        self._completed_weight += weight
        self._intra_fraction = 1.0

    def update_intra_stage(
        self,
        *,
        files_done: int = 0,
        files_total: int = 0,
        bytes_done: int = 0,
        bytes_total: int = 0,
    ) -> float:
        if bytes_total > 0:
            self._intra_fraction = min(1.0, bytes_done / bytes_total)
        elif files_total > 0:
            self._intra_fraction = min(1.0, files_done / files_total)
        return self._intra_fraction

    def percent(self) -> int:
        if not self._stage_weights:
            band = self.EXECUTE_END - self.EXECUTE_START
            return self.EXECUTE_START + int(band * self._intra_fraction)

        current_weight = self._stage_weights.get(self._current_stage, 1.0)
        weighted_done = self._completed_weight + current_weight * self._intra_fraction
        fraction = min(1.0, weighted_done / self._total_weight)
        band = self.EXECUTE_END - self.EXECUTE_START
        return self.EXECUTE_START + int(band * fraction)

    def stage_list(self) -> List[str]:
        return list(self._stage_weights.keys())
