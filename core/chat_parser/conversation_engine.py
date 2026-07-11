"""WhatsApp Conversation Recovery Engine — Phase 8.2."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.chat_parser.analytics import ChatRecoveryAnalytics
from core.chat_parser.conversation_builder import WhatsAppConversationBuilder
from core.chat_parser.models import RecoveryContext, RecoveryResult
from core.chat_parser.normalizer import load_recovery_artifacts
from core.chat_parser.search import ChatRecoverySearch
from core.messaging.bootstrap import create_messaging_engine
from core.messaging.parser_base import ParsedMessagingData, ParserContext


class WhatsAppConversationEngine:
    """Transform lawfully acquired WhatsApp evidence into reconstructed conversations."""

    APP_KEY = "whatsapp"

    def __init__(
        self,
        *,
        device_root: Path,
        evidence_root: Optional[Path] = None,
        case_number: str,
        device_uid: str,
        db_path: Optional[str] = None,
        log: Optional[Any] = None,
    ) -> None:
        self.device_root = Path(device_root)
        self.evidence_root = Path(evidence_root or self.device_root / "evidence")
        self.case_number = case_number
        self.device_uid = device_uid
        self.db_path = db_path
        self.log = log or (lambda level, msg: None)
        self.messaging_engine = create_messaging_engine(db_path)
        self.search = ChatRecoverySearch(db_path)
        self.analytics = ChatRecoveryAnalytics(db_path)

    def recover(
        self,
        *,
        evidence_index: Optional[List[Dict[str, Any]]] = None,
        publish_timeline: bool = True,
    ) -> RecoveryResult:
        """Run full recovery from all acquired artifacts (source-agnostic input)."""
        artifacts = load_recovery_artifacts(
            self.device_root,
            evidence_index,
            app_key=self.APP_KEY,
        )
        context = RecoveryContext(
            case_number=self.case_number,
            device_uid=self.device_uid,
            evidence_root=str(self.evidence_root),
            device_root=str(self.device_root),
            db_path=self.db_path,
        )
        builder = WhatsAppConversationBuilder(context, evidence_index or self._load_evidence_index())

        combined = ParsedMessagingData()
        processed = 0
        attachments_linked = 0

        for artifact in artifacts:
            if artifact.block_reason and not artifact.parser_ready:
                if artifact.capability == "catalog_only":
                    combined.warnings.append(f"Skipped encrypted artifact: {artifact.path}")
                continue
            if artifact.capability == "parse_conversations" and artifact.parser_ready:
                chunk = builder.from_sqlite_artifact(artifact)
                processed += 1
            elif artifact.capability == "parse_export" and artifact.parser_ready:
                chunk = builder.from_export_artifact(artifact)
                processed += 1
            elif artifact.capability in {"wal_sidecar", "shm_sidecar", "supplement_media"}:
                combined.warnings.append(f"Supplemental artifact indexed: {Path(artifact.path).name}")
                continue
            else:
                continue

            combined.conversations.extend(chunk.conversations)
            combined.timeline_events.extend(chunk.timeline_events)
            combined.warnings.extend(chunk.warnings)
            for conv in chunk.conversations:
                for msg in conv.messages:
                    attachments_linked += len(msg.attachments)

        if processed == 0:
            return RecoveryResult(
                status="partial",
                warnings=["No parser-ready WhatsApp sources in acquired evidence"],
                analytics=self.analytics.summary(self.case_number, self.device_uid, app_key=self.APP_KEY),
            )

        parser_context = ParserContext(
            case_number=self.case_number,
            device_uid=self.device_uid,
            evidence_root=str(self.evidence_root),
        )
        stored = self.messaging_engine.store_parsed_data(combined)
        timeline_count = 0
        if publish_timeline:
            timeline_count = self.messaging_engine.publish_timeline_events(stored, parser_context, combined)

        result = RecoveryResult(
            status="success",
            conversations=len(stored.conversations),
            messages=stored.new_messages,
            timeline_events=timeline_count,
            attachments_linked=attachments_linked,
            warnings=combined.warnings,
            analytics=self.analytics.summary(self.case_number, self.device_uid, app_key=self.APP_KEY),
        )
        self._write_recovery_summary(result, artifacts)
        self.log("INFO", f"WhatsApp recovery: {result.messages} messages, {result.conversations} conversations")
        return result

    def _load_evidence_index(self) -> List[Dict[str, Any]]:
        path = self.device_root / "evidence_index.json"
        if not path.exists():
            return []
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            return payload if isinstance(payload, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def _write_recovery_summary(self, result: RecoveryResult, artifacts: list) -> None:
        summary_path = self.device_root / "whatsapp_recovery_summary.json"
        payload = {
            "case_number": self.case_number,
            "device_uid": self.device_uid,
            "status": result.status,
            "conversations": result.conversations,
            "messages": result.messages,
            "timeline_events": result.timeline_events,
            "attachments_linked": result.attachments_linked,
            "artifacts_processed": len(artifacts),
            "warnings": result.warnings,
            "analytics": result.analytics,
        }
        with summary_path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)


# Alias for spec API naming
ConversationEngine = WhatsAppConversationEngine
