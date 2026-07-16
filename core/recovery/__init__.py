"""Deleted-data recovery helpers and manifest support."""

from core.recovery.manifest import RecoveryManifest, load_recovery_manifest, write_recovery_manifest
from core.recovery.recovery_engine import build_manifest_summary, classify_recovery_kind, source_label
from core.recovery.recovery_paths import ORPHAN_EXTENSIONS, RECOVERY_LOCATIONS
from core.recovery.recovery_service import DeletedRecoveryService

__all__ = [
    "RecoveryManifest",
    "load_recovery_manifest",
    "write_recovery_manifest",
    "build_manifest_summary",
    "classify_recovery_kind",
    "source_label",
    "ORPHAN_EXTENSIONS",
    "RECOVERY_LOCATIONS",
    "DeletedRecoveryService",
]
