"""Phase 10.1 artifact_targets API compatibility."""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

DEFAULT_ARTIFACT_STORAGE_ROOT = "/storage/emulated/0"

# Shared optional keyword names accepted by every artifact_targets implementation.
ARTIFACT_TARGETS_KWARGS = frozenset(
    {"android_profile", "storage_layout", "capability_report"}
)


def normalize_artifact_targets_args(
    package_or_storage_root: Any,
    package: Optional[Any] = None,
    *,
    android_profile: Any = None,
    storage_layout: Any = None,
    capability_report: Optional[Dict[str, Any]] = None,
) -> Tuple[str, Any]:
    """Resolve storage root and package for legacy and Phase 10.1 call styles.

    Supported forms::

        artifact_targets(package)
        artifact_targets(package, android_profile=...)
        artifact_targets(storage_root, package)
        artifact_targets(storage_root, package, android_profile=...)
    """
    if package is None and hasattr(package_or_storage_root, "package_name"):
        resolved_package = package_or_storage_root
        storage_root = DEFAULT_ARTIFACT_STORAGE_ROOT
        if storage_layout is not None and getattr(storage_layout, "primary_root", None):
            storage_root = str(storage_layout.primary_root)
        elif isinstance(capability_report, dict) and capability_report.get("storage_root"):
            storage_root = str(capability_report["storage_root"])
        return storage_root.rstrip("/"), resolved_package

    if package is None:
        raise TypeError("artifact_targets() missing package config argument")

    return str(package_or_storage_root).rstrip("/"), package
