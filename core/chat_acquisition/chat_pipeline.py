"""WhatsApp chat acquisition pipeline — discover through manifest."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from core.chat_acquisition.chat_capability import build_chat_capability
from core.chat_acquisition.chat_inventory import build_chat_inventory, write_chat_inventory
from core.chat_acquisition.chat_manifest import build_chat_manifest, write_chat_manifest
from core.chat_acquisition.chat_normalizer import normalize_whatsapp_sources
from core.chat_acquisition.chat_source_detector import discover_whatsapp_sources
from core.chat_acquisition.chat_workspace import ChatWorkspace


class ChatAcquisitionPipeline:
    """Dedicated messaging pipeline: Discover → Inventory → Acquire → … → Manifest."""

    STAGES = (
        "discover",
        "inventory",
        "acquire",
        "hash",
        "evidence",
        "parser",
        "conversation_builder",
        "timeline",
        "manifest",
    )

    def __init__(
        self,
        *,
        device_root: Path,
        evidence_root: Path,
        case_number: str,
        device_id: str,
        run_adb: Callable[..., str],
        storage_root: str,
        db_path: Optional[str] = None,
        log: Optional[Callable[[str, str], None]] = None,
        acquire_callback: Optional[Callable[[], Dict[str, Any]]] = None,
        timeout: int = 30,
    ) -> None:
        self.device_root = device_root
        self.evidence_root = evidence_root
        self.case_number = case_number
        self.device_id = device_id
        self.run_adb = run_adb
        self.storage_root = storage_root
        self.db_path = db_path
        self.log = log or (lambda level, msg: None)
        self.acquire_callback = acquire_callback
        self.timeout = timeout
        self.workspace = ChatWorkspace(device_root)
        self.stage_results: Dict[str, Any] = {}
        self.discovery: Dict[str, Any] = {}
        self.inventory: Dict[str, Any] = {}
        self.manifest: Dict[str, Any] = {}
        self.capability: Dict[str, Any] = {}
        self.evidence_index: List[Dict[str, Any]] = []
        self.errors: List[str] = []

    def run(self, *, skip_acquire: bool = False, skip_parser: bool = False) -> Dict[str, Any]:
        """Execute the full chat pipeline; never abort on single-artifact failure."""
        for stage in self.STAGES:
            if stage == "acquire" and skip_acquire:
                continue
            if stage in {"parser", "conversation_builder", "timeline"} and skip_parser:
                continue
            try:
                self._run_stage(stage)
            except Exception as exc:
                self.errors.append(f"{stage}: {exc}")
                self.log("WARNING", f"Chat pipeline stage {stage} failed: {exc}")
                self.stage_results[stage] = {"status": "error", "error": str(exc)}

        self.capability = build_chat_capability(
            self.inventory,
            manifest=self.manifest,
            parser_result=self.stage_results.get("parser"),
        )

        return {
            "status": "success" if not self.errors else "partial",
            "stages": self.stage_results,
            "discovery": self.discovery,
            "inventory": self.inventory,
            "manifest": self.manifest,
            "capability": self.capability,
            "errors": self.errors,
            "future_plugins": self.workspace.list_future_plugins(),
            "suggested_plugins": self.workspace.suggest_plugins(self.inventory),
        }

    def _run_stage(self, stage: str) -> None:
        self.log("INFO", f"Chat pipeline stage: {stage}")
        if stage == "discover":
            self.discovery = discover_whatsapp_sources(
                self.run_adb,
                self.storage_root,
                timeout=self.timeout,
                include_business=True,
            )
            self.stage_results[stage] = {"status": "success", "sources": self.discovery.get("total_candidates")}
            return

        if stage == "inventory":
            self.inventory = build_chat_inventory(self.discovery)
            write_chat_inventory(self.device_root, self.inventory)
            self.stage_results[stage] = {"status": "success", "recoverability": self.inventory.get("recoverability_percent")}
            return

        if stage == "acquire":
            if self.acquire_callback is None:
                self.stage_results[stage] = {"status": "skipped", "reason": "no acquire callback"}
                return
            result = self.acquire_callback()
            self.stage_results[stage] = result
            return

        if stage == "hash":
            self.stage_results[stage] = {"status": "success", "note": "hashing occurs during evidence registration"}
            return

        if stage == "evidence":
            self.evidence_index = self._load_evidence_index()
            self.stage_results[stage] = {"status": "success", "count": len(self.evidence_index)}
            return

        if stage == "parser":
            intel_result = self._run_source_intelligence()
            self.stage_results["source_intelligence"] = intel_result
            parser_result = self._run_recovery_engine()
            self.stage_results[stage] = parser_result
            return

        if stage == "conversation_builder":
            self.stage_results[stage] = {
                "status": "success",
                "messages": int((self.stage_results.get("parser") or {}).get("new_messages") or 0),
            }
            return

        if stage == "timeline":
            timeline_result = self._run_timeline()
            self.stage_results[stage] = timeline_result
            trail_result = self._run_trail()
            self.stage_results["trail"] = trail_result
            return

        if stage == "manifest":
            self.manifest = build_chat_manifest(
                self.discovery,
                evidence_index=self.evidence_index,
                acquisition_results=self.stage_results.get("acquire"),
                parser_result=self.stage_results.get("parser"),
                timeline_result=self.stage_results.get("timeline"),
                trail_result=self.stage_results.get("trail"),
            )
            write_chat_manifest(self.device_root, self.manifest)
            self.stage_results[stage] = {"status": "success", "artifacts": self.manifest.get("total_artifacts")}
            return

    def _load_evidence_index(self) -> List[Dict[str, Any]]:
        index_path = self.device_root / "evidence_index.json"
        if not index_path.exists():
            return []
        import json

        try:
            payload = json.loads(index_path.read_text(encoding="utf-8"))
            return payload if isinstance(payload, list) else []
        except Exception:
            return []

    def _run_source_intelligence(self) -> Dict[str, Any]:
        from core.chat_intelligence.chat_source_engine import ChatSourceEngine

        engine = ChatSourceEngine(
            device_root=self.device_root,
            evidence_root=self.evidence_root,
            case_number=self.case_number,
            device_id=self.device_id,
            run_adb=self.run_adb,
            log=self.log,
        )
        report = engine.analyze(
            evidence_index=self.evidence_index,
            discovery_by_app={"whatsapp": self.discovery},
            write_report=True,
        )
        whatsapp = (report.get("applications") or {}).get("whatsapp") or {}
        return {
            "status": "success",
            "recoverability": whatsapp.get("recoverability"),
            "recommended_strategy": whatsapp.get("recommended_strategy"),
            "best_source": whatsapp.get("best_source"),
        }

    def _run_recovery_engine(self) -> Dict[str, Any]:
        from core.chat_parser.conversation_engine import WhatsAppConversationEngine

        engine = WhatsAppConversationEngine(
            device_root=self.device_root,
            evidence_root=self.evidence_root,
            case_number=self.case_number,
            device_id=self.device_id,
            db_path=self.db_path,
            log=self.log,
        )
        result = engine.recover(evidence_index=self.evidence_index, publish_timeline=True)
        return {
            "app_key": "whatsapp",
            "sources_processed": 1 if result.messages else 0,
            "new_messages": result.messages,
            "timeline_events": result.timeline_events,
            "warnings": result.warnings,
            "status": result.status,
        }

    def _run_parser(self, intel_result: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        from core.messaging.bootstrap import create_messaging_engine
        from core.messaging.parser_base import ParserContext

        engine = create_messaging_engine(self.db_path)
        context = ParserContext(
            case_number=self.case_number,
            device_uid=self.device_id,
            evidence_root=str(self.evidence_root),
        )
        try:
            return engine.execute_parser("whatsapp", context, publish_timeline=True)
        except Exception as exc:
            return {"app_key": "whatsapp", "sources_processed": 0, "new_messages": 0, "error": str(exc)}

    def _run_timeline(self) -> Dict[str, Any]:
        try:
            from core.timeline.engine import TimelineEngine

            engine = TimelineEngine(self.db_path)
            return engine.build_timeline(self.case_number, self.device_id)
        except Exception as exc:
            return {"case_number": self.case_number, "device_uid": self.device_id, "new_events": 0, "error": str(exc)}

    def _run_trail(self) -> Dict[str, Any]:
        try:
            from core.trail.bootstrap import create_trail_engine

            engine = create_trail_engine(self.db_path)
            return engine.build_trails(self.case_number, self.device_id)
        except Exception as exc:
            return {"case_number": self.case_number, "device_uid": self.device_id, "trails_created": 0, "error": str(exc)}

    def normalized_sources(self) -> List[Any]:
        return normalize_whatsapp_sources(self.discovery, self.evidence_index)
