"""Validation engine orchestrator (Phase 7.8).

Reads evidence database, capability/coverage reports, timelines, trails,
and acquisition metadata only — never rescans the device.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from core.system.analytics import SystemAnalytics
from core.validation.coverage_analyzer import build_coverage_scores, overall_coverage_percent
from core.validation.missing_artifacts import analyze_missing_artifacts
from core.validation.models import ValidationReport
from core.validation.parser_readiness import build_parser_readiness
from core.validation.recoverability import build_chat_recoverability
from database.case_manager import CaseManager
from database.repositories.acquisition_repository import AcquisitionRepository
from database.repositories.conversation_repository import ConversationRepository
from database.repositories.evidence_repository import EvidenceRepository
from database.repositories.message_repository import MessageRepository
from database.repositories.timeline_repository import TimelineRepository
from database.repositories.trail_repository import TrailRepository, TrailSearchFilters


def _load_json(path: Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _flatten_system_summary(summary: Dict[str, Any]) -> Dict[str, Any]:
    wifi = summary.get("wifi_summary") or {}
    bluetooth = summary.get("bluetooth_summary") or {}
    sim = summary.get("sim_summary") or {}
    accounts = summary.get("account_summary") or {}
    storage = summary.get("storage_summary") or {}
    downloads = summary.get("download_summary") or {}
    documents = summary.get("recent_document_summary") or {}
    media = summary.get("media_summary") or {}
    applications = summary.get("application_summary") or {}

    return {
        "wifi": wifi.get("total_networks", 0),
        "bluetooth": bluetooth.get("total_paired_devices", 0) or bluetooth.get("total_devices", 0),
        "sim": sim.get("total_sim_cards", 0) or sim.get("total_entries", 0),
        "accounts": accounts.get("total_accounts", 0),
        "storage": storage.get("total_volumes", 0) or storage.get("total_entries", 0),
        "downloads": downloads.get("total_downloads", 0),
        "documents": documents.get("total_documents", 0),
        "media_metadata": media.get("total_media_items", 0) or media.get("total_items", 0),
        "applications": applications.get("total_applications", 0),
        "total_artifacts": (
            wifi.get("total_networks", 0)
            + bluetooth.get("total_paired_devices", 0)
            + sim.get("total_sim_cards", 0)
            + accounts.get("total_accounts", 0)
            + downloads.get("total_downloads", 0)
            + documents.get("total_documents", 0)
            + media.get("total_media_items", 0)
            + applications.get("total_applications", 0)
        ),
    }


class ValidationEngine:
    """Build investigator-friendly validation reports from stored artifacts."""

    def __init__(self, db_path: Optional[str] = None, cases_root: Optional[Path] = None) -> None:
        self.db_path = db_path
        self.cases_root = cases_root
        self._evidence_repo = EvidenceRepository(db_path)
        self._timeline_repo = TimelineRepository(db_path)
        self._trail_repo = TrailRepository(db_path)
        self._conversation_repo = ConversationRepository(db_path)
        self._message_repo = MessageRepository(db_path)
        self._acquisition_repo = AcquisitionRepository(db_path)
        self._system_analytics = SystemAnalytics(db_path)

    def _resolve_device_root(self, case_number: str, device_uid: str) -> Optional[Path]:
        if self.cases_root:
            device_root = self.cases_root / case_number / "devices" / device_uid
        else:
            case_manager = CaseManager()
            device_root = case_manager._case_dir(case_number) / "devices" / device_uid
        return device_root if device_root.exists() else None

    def _parser_counts(self, case_number: str, device_uid: str) -> Dict[str, Dict[str, int]]:
        apps = ("whatsapp", "telegram", "signal", "messenger", "instagram")
        return {
            app_key: {
                "conversations": self._conversation_repo.count(
                    case_number=case_number, device_uid=device_uid, app_key=app_key
                ),
                "messages": self._message_repo.count(
                    case_number=case_number, device_uid=device_uid, app_key=app_key
                ),
            }
            for app_key in apps
        }

    def _evidence_counts(self, case_number: str, device_uid: str) -> Dict[str, Any]:
        total = self._evidence_repo.count(case_number=case_number, device_uid=device_uid)
        by_category = self._evidence_repo.count_by_category(case_number=case_number, device_uid=device_uid)
        integrity = {
            "verified": self._evidence_repo.count(
                case_number=case_number, device_uid=device_uid, integrity_status="verified"
            ),
            "mismatched": self._evidence_repo.count(
                case_number=case_number, device_uid=device_uid, integrity_status="mismatched"
            ),
            "missing": self._evidence_repo.count(
                case_number=case_number, device_uid=device_uid, integrity_status="missing"
            ),
        }
        return {
            "total": total,
            "by_category": by_category,
            "integrity": integrity,
        }

    def _timeline_completeness(self, case_number: str, device_uid: str) -> Dict[str, Any]:
        total_events = self._timeline_repo.count(case_number=case_number, device_uid=device_uid)
        collectors = self._timeline_repo.list_distinct_collectors(case_number=case_number, device_uid=device_uid)
        categories = self._timeline_repo.list_distinct_categories(case_number=case_number, device_uid=device_uid)
        event_types = self._timeline_repo.list_distinct_event_types(case_number=case_number, device_uid=device_uid)
        trail_filters = TrailSearchFilters(case_number=case_number, device_uid=device_uid, limit=1)
        trail_count = self._trail_repo.count_trails(trail_filters)
        trail_types = self._trail_repo.count_by_trail_type(case_number=case_number, device_uid=device_uid)
        return {
            "timeline_events": total_events,
            "distinct_collectors": len(collectors),
            "distinct_categories": len(categories),
            "distinct_event_types": len(event_types),
            "trail_count": trail_count,
            "trail_types": trail_types,
            "complete": total_events > 0,
        }

    def build_report(self, case_number: str, device_uid: str) -> ValidationReport:
        """Produce a full validation report without rescanning the device."""
        device_root = self._resolve_device_root(case_number, device_uid)

        capability_report = _load_json(device_root / "capability_report.json") if device_root else None
        coverage_report = _load_json(device_root / "coverage_report.json") if device_root else None
        quality_score = _load_json(device_root / "quality_score.json") if device_root else None
        discovery_inventory = _load_json(device_root / "discovery_inventory.json") if device_root else None
        acquisition_summary = _load_json(device_root / "acquisition_summary.json") if device_root else None

        evidence_counts = self._evidence_counts(case_number, device_uid)
        by_category = evidence_counts.get("by_category") or {}
        system_full = self._system_analytics.overall_summary(case_number, device_uid)
        system_flat = _flatten_system_summary(system_full)

        coverage_scores = build_coverage_scores(
            capability_report,
            coverage_report,
            by_category,
            system_flat,
        )
        overall_pct = overall_coverage_percent(coverage_scores)

        missing = analyze_missing_artifacts(capability_report, coverage_report, system_flat)
        parser_counts = self._parser_counts(case_number, device_uid)
        recoverability = build_chat_recoverability(
            capability_report, coverage_report, quality_score, parser_counts
        )
        parser_readiness = build_parser_readiness(
            capability_report,
            coverage_report,
            parser_counts,
            browser_evidence_counts={},
            system_summary=system_flat,
        )

        acquisition_run = self._acquisition_repo.latest_for_device(case_number, device_uid)
        acquisition_quality = {
            "quality_score": quality_score or {},
            "acquisition_summary": acquisition_summary or {},
            "latest_run": acquisition_run or {},
        }

        timeline_completeness = self._timeline_completeness(case_number, device_uid)

        return ValidationReport(
            case_number=case_number,
            device_uid=device_uid,
            generated_at=datetime.now().isoformat(),
            coverage_scores=coverage_scores,
            overall_coverage_percent=overall_pct,
            missing_artifacts=missing,
            chat_recoverability=recoverability,
            parser_readiness=parser_readiness,
            acquisition_quality=acquisition_quality,
            timeline_completeness=timeline_completeness,
            evidence_counts=evidence_counts,
            metadata={
                "device_root": str(device_root) if device_root else None,
                "has_capability_report": capability_report is not None,
                "has_coverage_report": coverage_report is not None,
                "has_discovery_inventory": discovery_inventory is not None,
            },
        )
