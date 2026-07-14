"""Chat Investigation post-acquisition workflow (Phase 8.3.1).

WhatsApp order:
  detect → discover → acquire → register → source intelligence →
  best source → parser → conversations → timeline
"""

from __future__ import annotations

from time import perf_counter
from typing import Any, Callable, Dict, Optional


def run_chat_investigation_workflow(
    engine: Any,
    *,
    emit_pipeline: Optional[Callable[..., None]] = None,
) -> Dict[str, Any]:
    """Run parser and timeline stages in chat-investigation order."""
    results: Dict[str, Any] = {}

    if emit_pipeline:
        emit_pipeline("parser", "Chat source intelligence", fraction=0.0)

    intel_start = perf_counter()
    results["chat_source_intelligence"] = engine._run_chat_source_intelligence()
    results["chat_source_intelligence"]["elapsed_seconds"] = round(perf_counter() - intel_start, 3)

    if emit_pipeline:
        emit_pipeline("parser", "WhatsApp conversation recovery", fraction=0.35)

    recovery_start = perf_counter()
    results["whatsapp_recovery"] = _run_whatsapp_recovery(engine)
    results["whatsapp_recovery"]["elapsed_seconds"] = round(perf_counter() - recovery_start, 3)

    if emit_pipeline:
        emit_pipeline("parser", "Parsing messaging artifacts", fraction=0.65)

    parse_start = perf_counter()
    results["messaging"] = engine._parse_messaging_after_acquisition()
    results["messaging"]["elapsed_seconds"] = round(perf_counter() - parse_start, 3)

    results["browser"] = {
        "status": "skipped",
        "reason": "browser collectors disabled for chat investigation",
    }
    results["system"] = {
        "status": "skipped",
        "reason": "system collectors disabled for chat investigation",
    }

    if emit_pipeline:
        emit_pipeline("timeline", "Building timeline", fraction=0.0)

    timeline_start = perf_counter()
    results["timeline"] = engine._build_timeline_after_acquisition()
    results["timeline"]["elapsed_seconds"] = round(perf_counter() - timeline_start, 3)

    if emit_pipeline:
        emit_pipeline("build_trails", "Trail reconstruction", fraction=0.0)

    trail_start = perf_counter()
    results["trails"] = engine._build_trails_after_acquisition()
    results["trails"]["elapsed_seconds"] = round(perf_counter() - trail_start, 3)

    if emit_pipeline:
        emit_pipeline("parser", "Chat investigation workflow complete", fraction=1.0)

    return results


def _run_whatsapp_recovery(engine: Any) -> Dict[str, Any]:
    try:
        from core.chat_parser.conversation_engine import WhatsAppConversationEngine

        recovery_engine = WhatsAppConversationEngine(
            device_root=engine.device_root,
            evidence_root=engine.evidence_root,
            case_number=engine.case_number,
            device_id=engine.device_id,
            run_adb=engine.run_adb,
            log=engine._log,
            db_path=engine.db_path,
        )
        return recovery_engine.recover(write_report=True)
    except Exception as exc:
        engine._diagnostic("WARNING", f"WhatsApp recovery failed: {exc}")
        return {"status": "error", "error": str(exc)}
