"""Universal Android acquisition framework (Phase 10.1)."""

from core.android.android_profile import AndroidProfile
from core.android.compatibility_engine import CompatibilityEngine
from core.android.acquisition_planner import AcquisitionPlan, AcquisitionPlanner, PlanItem
from core.android.compatibility_report import build_compatibility_report, write_compatibility_report
from core.android.storage_profiles import StorageLayout, StorageVolume

__all__ = [
    "AndroidProfile",
    "AcquisitionPlan",
    "AcquisitionPlanner",
    "CompatibilityEngine",
    "PlanItem",
    "StorageLayout",
    "StorageVolume",
    "build_compatibility_report",
    "write_compatibility_report",
]