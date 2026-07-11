"""Build complete acquisition diagnostics report (Phase 7.9)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.acquisition.chat_diagnostics import build_chat_acquisition_diagnostics
from core.acquisition.diagnostics import AcquisitionDiagnosticsCollector
from core.acquisition.integrity_validation import validate_evidence_integrity
from core.acquisition.optimizer import analyze_acquisition, generate_optimization_suggestions
from core.acquisition.performance_metrics import build_performance_metrics
from database.repositories.conversation_repository import ConversationRepository
from database.repositories.message_repository import MessageRepository


def build_acquisition_diagnostics_report(
    collector: AcquisitionDiagnosticsCollector,
    *,
    evidence_index: Optional[List[Dict[str, Any]]] = None,
    skip_log: Optional[List[Dict[str, Any]]] = None,
    capability_report: Optional[Dict[str, Any]] = None,
    coverage_report: Optional[Dict[str, Any]] = None,
    messaging_result: Optional[Dict[str, Any]] = None,
    timeline_result: Optional[Dict[str, Any]] = None,
    trail_result: Optional[Dict[str, Any]] = None,
    integrity_verification: Optional[Dict[str, Any]] = None,
    evidence_registered: int = 0,
    total_bytes: int = 0,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Assemble the full diagnostics payload for export and UI."""
    base = collector.as_dict()
    analysis = analyze_acquisition(base, evidence_index=evidence_index, skip_log=skip_log)
    suggestions = generate_optimization_suggestions(analysis)

    parser_counts: Dict[str, Dict[str, int]] = {}
    if db_path or collector.case_number:
        conv_repo = ConversationRepository(db_path)
        msg_repo = MessageRepository(db_path)
        for app_key in ("whatsapp", "telegram", "signal", "messenger", "instagram"):
            parser_counts[app_key] = {
                "conversations": conv_repo.count(
                    case_number=collector.case_number, device_uid=collector.device_uid, app_key=app_key
                ),
                "messages": msg_repo.count(
                    case_number=collector.case_number, device_uid=collector.device_uid, app_key=app_key
                ),
            }

    chat_diagnostics = build_chat_acquisition_diagnostics(
        capability_report=capability_report,
        coverage_report=coverage_report,
        messaging_result=messaging_result,
        parser_counts=parser_counts,
        artifact_diagnostics=base.get("artifacts"),
    )

    integrity = validate_evidence_integrity(
        collector.case_number,
        collector.device_uid,
        db_path=db_path,
        integrity_verification=integrity_verification,
    )

    performance = build_performance_metrics(
        diagnostics=base,
        stage_timings=base.get("stage_timings"),
        timeline_result=timeline_result,
        trail_result=trail_result,
        messaging_result=messaging_result,
        evidence_registered=evidence_registered,
        total_bytes=total_bytes,
    )

    return {
        **base,
        "analysis": analysis,
        "optimization_suggestions": suggestions,
        "chat_diagnostics": chat_diagnostics,
        "integrity_validation": integrity,
        "performance_metrics": performance,
    }
