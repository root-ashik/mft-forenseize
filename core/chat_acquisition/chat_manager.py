"""Chat Acquisition Center — primary orchestrator for WhatsApp chat evidence."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from core.acquisition.discovery import discover_storage_root
from core.chat_acquisition.chat_capability import build_chat_capability
from core.chat_acquisition.chat_inventory import build_chat_inventory, write_chat_inventory
from core.chat_acquisition.chat_manifest import build_chat_manifest, write_chat_manifest
from core.chat_acquisition.chat_pipeline import ChatAcquisitionPipeline
from core.chat_acquisition.chat_source_detector import discover_whatsapp_sources
from core.chat_acquisition.chat_workspace import ChatWorkspace


class ChatAcquisitionManager:
    """Entry point for Phase 8.1 WhatsApp Chat Acquisition Center."""

    def __init__(
        self,
        *,
        device_root: Path,
        evidence_root: Path,
        case_number: str,
        device_id: str,
        run_adb: Callable[..., str],
        db_path: Optional[str] = None,
        log: Optional[Callable[[str, str], None]] = None,
        acquire_callback: Optional[Callable[[], Dict[str, Any]]] = None,
        timeout: int = 30,
    ) -> None:
        self.device_root = Path(device_root)
        self.evidence_root = Path(evidence_root)
        self.case_number = case_number
        self.device_id = device_id
        self.run_adb = run_adb
        self.db_path = db_path
        self.log = log or (lambda level, msg: None)
        self.acquire_callback = acquire_callback
        self.timeout = timeout
        self.workspace = ChatWorkspace(self.device_root)
        self.storage_root = discover_storage_root(run_adb, timeout=timeout)

    def discover(self) -> Dict[str, Any]:
        """Non-destructive WhatsApp source discovery."""
        self.log("INFO", "Chat Acquisition Center: discovering WhatsApp sources")
        return discover_whatsapp_sources(
            self.run_adb,
            self.storage_root,
            timeout=self.timeout,
            include_business=True,
        )

    def build_inventory(self, discovery: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        discovery = discovery or self.discover()
        inventory = build_chat_inventory(discovery)
        write_chat_inventory(self.device_root, inventory)
        return inventory

    def build_manifest(
        self,
        discovery: Dict[str, Any],
        *,
        evidence_index: Optional[list] = None,
        parser_result: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        manifest = build_chat_manifest(
            discovery,
            evidence_index=evidence_index,
            parser_result=parser_result,
        )
        write_chat_manifest(self.device_root, manifest)
        return manifest

    def assess_capability(
        self,
        inventory: Dict[str, Any],
        *,
        manifest: Optional[Dict[str, Any]] = None,
        parser_result: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return build_chat_capability(inventory, manifest=manifest, parser_result=parser_result)

    def run_full_pipeline(self, *, skip_acquire: bool = False, skip_parser: bool = False) -> Dict[str, Any]:
        """Execute the complete chat acquisition workflow."""
        pipeline = ChatAcquisitionPipeline(
            device_root=self.device_root,
            evidence_root=self.evidence_root,
            case_number=self.case_number,
            device_id=self.device_id,
            run_adb=self.run_adb,
            storage_root=self.storage_root,
            db_path=self.db_path,
            log=self.log,
            acquire_callback=self.acquire_callback,
            timeout=self.timeout,
        )
        result = pipeline.run(skip_acquire=skip_acquire, skip_parser=skip_parser)
        self._write_summary(result)
        return result

    def _write_summary(self, result: Dict[str, Any]) -> None:
        summary_path = self.device_root / "chat_acquisition_summary.json"
        payload = {
            "case_number": self.case_number,
            "device_uid": self.device_id,
            "status": result.get("status"),
            "capability": result.get("capability"),
            "recoverability_percent": (result.get("inventory") or {}).get("recoverability_percent"),
            "errors": result.get("errors"),
            "suggested_plugins": result.get("suggested_plugins"),
            "future_plugins": result.get("future_plugins"),
        }
        with summary_path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)

    def load_inventory(self) -> Optional[Dict[str, Any]]:
        path = self.device_root / "chat_inventory.json"
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def load_manifest(self) -> Optional[Dict[str, Any]]:
        path = self.device_root / "chat_manifest.json"
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
