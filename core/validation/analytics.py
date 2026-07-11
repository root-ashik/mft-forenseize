"""Validation analytics (Phase 7.8)."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.validation.coverage_analyzer import overall_coverage_percent
from core.validation.models import ValidationReport
from core.validation.validation_engine import ValidationEngine


class ValidationAnalytics:
    """Aggregate validation metrics across cases and history."""

    def __init__(self, db_path: Optional[str] = None, cases_root: Optional[Path] = None) -> None:
        self.engine = ValidationEngine(db_path=db_path, cases_root=cases_root)
        self.cases_root = cases_root
        self._history_path = (cases_root or Path("cases")) / ".validation_history.json"

    def _load_history(self) -> List[Dict[str, Any]]:
        if not self._history_path.exists():
            return []
        try:
            data = json.loads(self._history_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def _save_history_entry(self, report: ValidationReport) -> None:
        history = self._load_history()
        entry = {
            "case_number": report.case_number,
            "device_uid": report.device_uid,
            "generated_at": report.generated_at,
            "overall_coverage_percent": report.overall_coverage_percent,
            "evidence_total": report.evidence_counts.get("total", 0),
        }
        history.append(entry)
        self._history_path.parent.mkdir(parents=True, exist_ok=True)
        self._history_path.write_text(json.dumps(history, indent=2), encoding="utf-8")

    def record_report(self, report: ValidationReport) -> None:
        """Append report snapshot to coverage history."""
        self._save_history_entry(report)

    def most_commonly_missing_artifacts(self, report: ValidationReport, limit: int = 10) -> List[Dict[str, Any]]:
        missing = [item for item in report.missing_artifacts if item.status == "Missing"]
        counter = Counter(item.artifact_name for item in missing)
        return [{"artifact_name": name, "count": count} for name, count in counter.most_common(limit)]

    def average_acquisition_coverage(self, reports: Optional[List[ValidationReport]] = None) -> float:
        if reports:
            if not reports:
                return 0.0
            return round(sum(r.overall_coverage_percent for r in reports) / len(reports), 1)
        history = self._load_history()
        if not history:
            return 0.0
        values = [entry.get("overall_coverage_percent", 0.0) for entry in history]
        return round(sum(values) / len(values), 1)

    def coverage_history(self, case_number: Optional[str] = None) -> List[Dict[str, Any]]:
        history = self._load_history()
        if case_number:
            return [entry for entry in history if entry.get("case_number") == case_number]
        return history

    def application_success_rates(self, report: ValidationReport) -> Dict[str, float]:
        """Success rate = acquired artifacts / total catalog artifacts per application."""
        by_app: Dict[str, List[str]] = defaultdict(list)
        for item in report.missing_artifacts:
            if item.status == "Not Applicable":
                continue
            by_app[item.application].append(item.status)

        rates: Dict[str, float] = {}
        for app, statuses in by_app.items():
            if not statuses:
                continue
            acquired = sum(1 for status in statuses if status == "Acquired")
            rates[app] = round((acquired / len(statuses)) * 100.0, 1)
        return rates

    def summary(self, case_number: str, device_uid: str, *, record: bool = True) -> Dict[str, Any]:
        report = self.engine.build_report(case_number, device_uid)
        if record:
            self.record_report(report)
        return {
            "report": report.as_dict(),
            "most_commonly_missing": self.most_commonly_missing_artifacts(report),
            "average_coverage": self.average_acquisition_coverage([report]),
            "coverage_history": self.coverage_history(case_number),
            "application_success_rates": self.application_success_rates(report),
        }
