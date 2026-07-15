"""Best-effort recovery of deleted or orphaned files from accessible locations."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from core.acquisition.base import BaseCollector

# Android / OEM locations that may retain deleted or recoverable media.
RECOVERY_RELATIVE_PATHS = (
    "LOST.DIR",
    ".Trash",
    ".trash",
    "Trash",
    "Download/.Trash",
    "DCIM/.thumbnails",
    "Pictures/.thumbnails",
    "Android/data/com.google.android.apps.photos/files/trash",
    "Android/media/com.whatsapp/WhatsApp/.Trash",
)


class DeletedRecoveryCollector(BaseCollector):
    """Pull known trash / lost-and-found folders when accessible via ADB."""

    name = "deleted_file_recovery"
    label = "Deleted File Recovery"

    def get_remote_roots(self) -> List[str]:
        roots: List[str] = []
        for storage_root in self._accessible_storage_roots():
            for relative in RECOVERY_RELATIVE_PATHS:
                roots.append(f"{storage_root.rstrip('/')}/{relative}")
        return roots

    def collect(self) -> Dict[str, Any]:
        target_root = self._ensure_dir(self.ctx.evidence_root / "recovered_deleted")
        recovered: List[str] = []

        for remote_path in self.get_remote_roots():
            self.ctx.diagnostic("INFO", f"Deleted recovery: probe {remote_path}")
            safe_name = remote_path.strip("/").replace("/", "__") or "root"
            local_path = target_root / safe_name
            try:
                if self._pull_remote_path(
                    remote_path,
                    local_path,
                    stage_label="Deleted Recovery",
                    source_hint=remote_path,
                ):
                    recovered.append(remote_path)
            except Exception as exc:
                self.ctx.diagnostic("INFO", f"Deleted recovery skip {remote_path}: {exc}")

        self.ctx.write_log("extract_deleted_recovery", "success" if recovered else "partial")
        self.ctx.log(
            "SUCCESS" if recovered else "INFO",
            f"Deleted file recovery: {len(recovered)} location(s) scanned",
        )
        return {
            "status": "success" if recovered else "partial",
            "path": str(target_root),
            "recovered_paths": recovered,
            "logs": [self.ctx.log("INFO", "Deleted file recovery scan")],
        }
