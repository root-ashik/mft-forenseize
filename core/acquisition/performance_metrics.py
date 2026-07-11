"""Acquisition performance metrics (Phase 7.9)."""

from __future__ import annotations

from typing import Any, Dict, Optional


def build_performance_metrics(
    *,
    diagnostics: Dict[str, Any],
    stage_timings: Optional[Dict[str, float]] = None,
    timeline_result: Optional[Dict[str, Any]] = None,
    trail_result: Optional[Dict[str, Any]] = None,
    messaging_result: Optional[Dict[str, Any]] = None,
    evidence_registered: int = 0,
    total_bytes: int = 0,
) -> Dict[str, Any]:
    """Compute throughput and timing metrics from a completed acquisition."""
    stage_timings = stage_timings or diagnostics.get("stage_timings") or {}
    elapsed = float(diagnostics.get("elapsed_seconds") or 0) or sum(stage_timings.values()) or 1.0

    artifacts = diagnostics.get("artifacts") or []
    bytes_transferred = sum(int(a.get("bytes_transferred") or 0) for a in artifacts)
    if total_bytes and bytes_transferred == 0:
        bytes_transferred = total_bytes

    files_acquired = sum(1 for a in artifacts if a.get("success") and a.get("acquisition_attempted"))
    if evidence_registered and files_acquired == 0:
        files_acquired = evidence_registered

    acquisition_throughput_mbps = (bytes_transferred / elapsed / (1024 * 1024)) if elapsed else 0.0
    files_per_second = files_acquired / elapsed if elapsed else 0.0
    evidence_registration_speed = evidence_registered / elapsed if elapsed and evidence_registered else 0.0

    timeline_elapsed = float((timeline_result or {}).get("elapsed_seconds") or stage_timings.get("build_timeline", 0))
    timeline_events = int((timeline_result or {}).get("new_events") or 0)
    timeline_throughput = timeline_events / timeline_elapsed if timeline_elapsed else 0.0

    trail_elapsed = float((trail_result or {}).get("elapsed_seconds") or stage_timings.get("build_trails", 0))
    trails_total = int((trail_result or {}).get("trails_total") or (trail_result or {}).get("trails_created") or 0)
    trail_throughput = trails_total / trail_elapsed if trail_elapsed else 0.0

    parser_messages = 0
    parser_sources = 0
    if isinstance(messaging_result, dict):
        for block in messaging_result.values():
            if isinstance(block, dict):
                parser_messages += int(block.get("new_messages") or block.get("new_artifacts") or 0)
                parser_sources += int(block.get("sources_processed") or 0)
    parser_elapsed = sum(v for k, v in stage_timings.items() if "media" in k or "messaging" in k) or elapsed * 0.1
    parser_throughput = parser_messages / parser_elapsed if parser_elapsed else 0.0

    return {
        "elapsed_seconds": round(elapsed, 3),
        "bytes_transferred": bytes_transferred,
        "files_acquired": files_acquired,
        "acquisition_throughput_mbps": round(acquisition_throughput_mbps, 3),
        "files_per_second": round(files_per_second, 3),
        "evidence_registration_speed": round(evidence_registration_speed, 3),
        "timeline_generation_seconds": round(timeline_elapsed, 3),
        "timeline_events_per_second": round(timeline_throughput, 3),
        "trail_generation_seconds": round(trail_elapsed, 3),
        "trails_per_second": round(trail_throughput, 3),
        "parser_messages_per_second": round(parser_throughput, 3),
        "parser_sources_processed": parser_sources,
        "parser_messages_parsed": parser_messages,
        "stage_timings": stage_timings,
    }
