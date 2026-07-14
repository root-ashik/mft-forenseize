"""Forensic evidence review workspace (three-pane redesign).

Public API re-exported for dashboard, timeline viewer, conversation viewer, and tests.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

from ui.evidence_viewer.main_window import EvidenceViewer
from ui.evidence_viewer.query_builder import (
    build_evidence_query_kwargs,
    classify_evidence_category,
    detect_file_kind,
    format_file_size,
    resolve_date_range,
    resolve_sort_order_by,
    scope_label,
)
from ui.evidence_viewer.workers import EvidenceQueryWorker


def format_json_text(text: str) -> str:
    try:
        payload = json.loads(text)
        return json.dumps(payload, indent=2)
    except Exception:
        return text


def format_results_summary(
    shown: int,
    matching_total: int,
    overall_total: int,
    scope_text: str,
    page_size: int,
    page_index: int = 0,
) -> str:
    noun = "item" if matching_total == 1 else "items"
    if shown < matching_total:
        total_pages = max(1, (matching_total + page_size - 1) // page_size)
        if total_pages > 1:
            page_num = page_index + 1
            return (
                f"Page {page_num}/{total_pages}: showing {shown} of {matching_total} {noun}"
                f"{scope_text} (page size {page_size})"
            )
        return f"Showing {shown} of {matching_total} {noun}{scope_text} (page size {page_size})"
    return f"{matching_total} {noun}{scope_text} of {overall_total} total"


def filter_evidence_records(records: List[Dict[str, Any]], query: str) -> List[Dict[str, Any]]:
    normalized_query = (query or "").strip().lower()
    if not normalized_query:
        return records
    return [
        record
        for record in records
        if normalized_query in (record.get("filename", "") or "").lower()
        or normalized_query in (record.get("path", "") or "").lower()
        or normalized_query in (record.get("sha256", "") or "").lower()
        or normalized_query in (record.get("md5", "") or "").lower()
        or normalized_query in (record.get("file_type", "") or "").lower()
        or normalized_query in (record.get("category", "") or "").lower()
    ]


__all__ = [
    "EvidenceViewer",
    "EvidenceQueryWorker",
    "build_evidence_query_kwargs",
    "classify_evidence_category",
    "detect_file_kind",
    "filter_evidence_records",
    "format_file_size",
    "format_json_text",
    "format_results_summary",
    "resolve_date_range",
    "resolve_sort_order_by",
    "scope_label",
]
