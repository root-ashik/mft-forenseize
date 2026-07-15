"""Acquisition plan builder from discovery inventory (Phase 10.1.2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

from core.android.android_profile import AndroidProfile
from core.android.capability_matrix import evaluate_collector_support
from core.android.storage_profiles import StorageLayout

STAGE_FOLDER_HINTS: Dict[str, tuple[str, ...]] = {
    "downloads": ("Download",),
    "documents": ("Documents",),
    "music": ("Music",),
    "media_files": ("DCIM", "Pictures", "Movies"),
    "browser_artifacts": ("Android/data",),
    "file_system_inventory": (),
}


@dataclass
class PlanItem:
    artifact_id: str
    stage: str
    collector: str
    application: str
    label: str
    remote_paths: List[str] = field(default_factory=list)
    status: str = "planned"
    priority: int = 100
    estimated_files: int = 0
    estimated_bytes: int = 0
    supported_method: str = "adb_pull"
    expected_destination: str = ""
    restrictions: List[str] = field(default_factory=list)
    source: str = "discovery_inventory"

    def as_dict(self) -> Dict[str, Any]:
        return {
            "artifact_id": self.artifact_id,
            "stage": self.stage,
            "collector": self.collector,
            "application": self.application,
            "label": self.label,
            "remote_paths": list(self.remote_paths),
            "status": self.status,
            "priority": self.priority,
            "estimated_files": self.estimated_files,
            "estimated_bytes": self.estimated_bytes,
            "supported_method": self.supported_method,
            "expected_destination": self.expected_destination,
            "restrictions": list(self.restrictions),
            "source": self.source,
        }


@dataclass
class AcquisitionPlan:
    profile: AndroidProfile
    storage: StorageLayout
    items: List[PlanItem] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    skipped_stages: List[str] = field(default_factory=list)

    @property
    def planned_files(self) -> int:
        return sum(item.estimated_files for item in self.items if item.status == "planned")

    @property
    def planned_bytes(self) -> int:
        return sum(item.estimated_bytes for item in self.items if item.status != "skipped")

    @property
    def completed_files(self) -> int:
        return sum(item.estimated_files for item in self.items if item.status == "completed")

    @property
    def completed_bytes(self) -> int:
        return sum(item.estimated_bytes for item in self.items if item.status == "completed")

    def as_dict(self) -> Dict[str, Any]:
        return {
            "created_at": self.created_at,
            "profile": self.profile.as_dict(),
            "storage": self.storage.as_dict(),
            "planned_files": self.planned_files,
            "planned_bytes": self.planned_bytes,
            "completed_files": self.completed_files,
            "completed_bytes": self.completed_bytes,
            "skipped_stages": list(self.skipped_stages),
            "items": [item.as_dict() for item in self.items],
        }


class AcquisitionPlanner:
    """Build acquisition plan items from real discovery inventory — never fabricate."""

    STAGE_APP_MAP = {
        "whatsapp_media": "WhatsApp",
        "telegram_media": "Telegram",
        "signal_media": "Signal",
        "messenger_media": "Messenger",
        "instagram_media": "Instagram",
        "media_files": "Media",
        "downloads": "Downloads",
        "documents": "Documents",
        "music": "Music",
        "browser_artifacts": "Browser",
        "contacts": "Contacts",
        "device_information": "Device",
        "installed_apps": "Apps",
        "system_artifacts": "System",
        "file_system_inventory": "Inventory",
    }

    def __init__(
        self,
        profile: AndroidProfile,
        storage: StorageLayout,
        *,
        capability_report: Optional[Dict[str, Any]] = None,
        discovery_inventory: Optional[Dict[str, Any]] = None,
        discovery_summary: Optional[Dict[str, Any]] = None,
        enabled_stages: Optional[List[str]] = None,
        skipped_stages: Optional[List[str]] = None,
    ) -> None:
        self.profile = profile
        self.storage = storage
        self.capability_report = capability_report or {}
        self.discovery_inventory = discovery_inventory or {}
        self.discovery_summary = discovery_summary or {}
        self.enabled_stages = enabled_stages or []
        self.skipped_stages = list(skipped_stages or [])

    def build(self) -> AcquisitionPlan:
        plan = AcquisitionPlan(profile=self.profile, storage=self.storage, skipped_stages=self.skipped_stages)
        priority = 0

        for stage in self.enabled_stages:
            support = evaluate_collector_support(self.profile, stage)
            app = self.STAGE_APP_MAP.get(stage, stage.replace("_", " ").title())
            inv = self._inventory_for_stage(stage)
            restrictions = list(support.get("restrictions") or [])

            if not inv["has_data"]:
                restrictions.append("no_inventory_data")
                item = PlanItem(
                    artifact_id=f"{stage}:none",
                    stage=stage,
                    collector=stage,
                    application=app,
                    label=stage.replace("_", " ").title(),
                    remote_paths=[],
                    status="skipped",
                    priority=priority,
                    estimated_files=0,
                    estimated_bytes=0,
                    supported_method=str(support.get("method", "adb_pull")),
                    expected_destination=f"evidence/{stage}",
                    restrictions=restrictions,
                    source="discovery_inventory",
                )
                plan.items.append(item)
                priority += 1
                continue

            item = PlanItem(
                artifact_id=f"{stage}:inventory",
                stage=stage,
                collector=stage,
                application=app,
                label=inv.get("label") or stage.replace("_", " ").title(),
                remote_paths=list(inv.get("paths") or []),
                status="planned" if support["supported"] else "skipped",
                priority=priority,
                estimated_files=int(inv.get("files") or 0),
                estimated_bytes=int(inv.get("bytes") or 0),
                supported_method=str(support.get("method", "adb_pull")),
                expected_destination=f"evidence/{stage}",
                restrictions=restrictions,
                source=str(inv.get("source") or "discovery_inventory"),
            )
            plan.items.append(item)
            priority += 1

        return plan

    def _inventory_for_stage(self, stage: str) -> Dict[str, Any]:
        summary = self.discovery_summary.get(stage)
        if isinstance(summary, dict) and (summary.get("file_count") or summary.get("roots")):
            return {
                "has_data": True,
                "files": int(summary.get("file_count") or 0),
                "bytes": int(summary.get("estimated_size_bytes") or 0),
                "paths": list(summary.get("roots") or []),
                "label": summary.get("label") or stage.replace("_", " ").title(),
                "source": "discovery_summary",
            }

        if stage.endswith("_media"):
            return self._messaging_inventory(stage)

        hints = STAGE_FOLDER_HINTS.get(stage, ())
        if hints:
            return self._folder_inventory(stage, hints)

        if stage in {"device_information", "installed_apps", "contacts", "system_artifacts"}:
            return {
                "has_data": True,
                "files": 1,
                "bytes": 0,
                "paths": [],
                "label": self.STAGE_APP_MAP.get(stage, stage),
                "source": "metadata_collector",
            }

        entries = self.discovery_inventory.get("entries") or []
        if stage == "file_system_inventory" and entries:
            files = sum(int(e.get("estimated_files") or 0) for e in entries if e.get("accessible"))
            bytes_total = sum(int(e.get("estimated_bytes") or 0) for e in entries if e.get("accessible"))
            paths = [e.get("path") for e in entries if e.get("accessible") and e.get("path")]
            if files or paths:
                return {
                    "has_data": True,
                    "files": files,
                    "bytes": bytes_total,
                    "paths": paths,
                    "label": "File System Inventory",
                    "source": "discovery_inventory",
                }

        return {"has_data": False, "files": 0, "bytes": 0, "paths": []}

    def _messaging_inventory(self, stage: str) -> Dict[str, Any]:
        app_key = stage.replace("_media", "")
        messaging = self.capability_report.get("messaging") or {}
        app_block = messaging.get(app_key) or {}
        if not app_block.get("installed"):
            return {"has_data": False, "files": 0, "bytes": 0, "paths": []}

        packages = app_block.get("packages") or {}
        primary = packages.get(app_key) or next(iter(packages.values()), {})
        paths: List[str] = []
        files = 0
        for target in (primary.get("targets") or {}).values():
            if target.get("available"):
                files += int(target.get("estimated_files") or 0)
            for probe in target.get("paths") or []:
                if probe.get("accessible") and probe.get("path"):
                    paths.append(probe["path"])

        if summary := self.discovery_summary.get(stage):
            files = max(files, int(summary.get("file_count") or 0))
            paths.extend(summary.get("roots") or [])

        deduped = list(dict.fromkeys(paths))
        if files or deduped:
            return {
                "has_data": True,
                "files": files,
                "bytes": 0,
                "paths": deduped,
                "label": primary.get("display_name") or app_key.title(),
                "source": "capability_and_discovery",
            }
        return {"has_data": False, "files": 0, "bytes": 0, "paths": []}

    def _folder_inventory(self, stage: str, hints: tuple[str, ...]) -> Dict[str, Any]:
        entries = self.discovery_inventory.get("entries") or []
        paths: List[str] = []
        files = 0
        bytes_total = 0
        for entry in entries:
            if not entry.get("accessible"):
                continue
            path = str(entry.get("path") or "")
            if any(f"/{hint}" in path or path.endswith(hint) for hint in hints):
                paths.append(path)
                files += int(entry.get("estimated_files") or 0)
                bytes_total += int(entry.get("estimated_bytes") or 0)
        if paths:
            return {
                "has_data": True,
                "files": files,
                "bytes": bytes_total,
                "paths": paths,
                "label": self.STAGE_APP_MAP.get(stage, stage),
                "source": "discovery_inventory",
            }
        return {"has_data": False, "files": 0, "bytes": 0, "paths": []}
