"""Pull all accessible shared-storage files from every discovered volume."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Set

from core.acquisition.base import BaseCollector
from core.acquisition.shell_utils import is_sandbox_path

# Folders commonly missed by category-specific collectors.
EXTRA_RELATIVE_FOLDERS = (
    "Alarms",
    "Ringtones",
    "Notifications",
    "Recordings",
    "Bluetooth",
    "Podcasts",
    "Audiobooks",
    "Screenshots",
    "Camera",
    "WhatsApp",
    "Telegram",
    "Signal",
    "Download",
    "DCIM",
    "Pictures",
    "Movies",
    "Music",
    "Documents",
)

# Skip re-pulling paths owned by sandbox / app-private areas.
SKIP_PREFIXES = (
    "/data/data/",
    "/data/user/",
)


class FullStorageCollector(BaseCollector):
    """Best-effort full logical pull of user-accessible device storage."""

    name = "full_device_storage"
    label = "Full Device Storage"

    def get_remote_roots(self) -> List[str]:
        roots: List[str] = []
        for storage_root in self._accessible_storage_roots():
            roots.append(storage_root)
            for folder in EXTRA_RELATIVE_FOLDERS:
                roots.append(f"{storage_root.rstrip('/')}/{folder}")
            android_media = f"{storage_root.rstrip('/')}/Android/media"
            roots.append(android_media)
        return roots

    def _should_skip_remote(self, remote_path: str) -> bool:
        normalized = (remote_path or "").strip()
        if not normalized:
            return True
        if is_sandbox_path(normalized):
            return True
        for prefix in SKIP_PREFIXES:
            if normalized.startswith(prefix):
                return True
        # Scoped app-private storage on Android 11+.
        if "/Android/data/" in normalized or "/Android/obb/" in normalized:
            return True
        return False

    def collect(self) -> Dict[str, Any]:
        target_root = self._ensure_dir(self.ctx.evidence_root / "full_device_storage")
        acquired_sources: Set[str] = set()
        errors: List[str] = []

        for storage_root in self._accessible_storage_roots():
            if self._should_skip_remote(storage_root):
                continue
            volume_tag = Path(storage_root.replace("/storage/", "").replace("/", "_") or "primary")
            local_root = target_root / volume_tag
            self.ctx.diagnostic("INFO", f"Full storage: pull START -> {storage_root}")
            try:
                pulled = self._pull_remote_path(
                    storage_root,
                    local_root,
                    stage_label=f"Full Storage ({volume_tag})",
                    source_hint=storage_root,
                )
                if pulled:
                    acquired_sources.add(storage_root)
            except Exception as exc:
                errors.append(f"{storage_root}: {exc}")
                self.ctx.diagnostic("WARNING", f"Full storage partial failure {storage_root}: {exc}")

        status = "success" if acquired_sources else "partial"
        if not acquired_sources and errors:
            status = "error"
        self.ctx.write_log("extract_full_device_storage", status)
        self.ctx.log(
            "SUCCESS" if acquired_sources else "WARNING",
            f"Full device storage: {len(acquired_sources)} volume(s) acquired",
        )
        return {
            "status": status,
            "path": str(target_root),
            "volumes": sorted(acquired_sources),
            "errors": errors,
            "logs": [self.ctx.log("INFO", "Full device storage acquisition")],
        }
