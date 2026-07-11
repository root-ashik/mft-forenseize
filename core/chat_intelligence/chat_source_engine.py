"""Chat Source Intelligence Engine — decides WHAT should be parsed before parsers run."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from core.acquisition.discovery import discover_storage_root
from core.chat_intelligence.chat_source_analyzer import (
    APP_KEYS,
    analyze_application,
    discover_app_sources,
)


REPORT_FILENAME = "chat_source_report.json"


class ChatSourceEngine:
    """Analyze messaging applications and recommend the best parser input source."""

    def __init__(
        self,
        *,
        device_root: Path,
        evidence_root: Optional[Path] = None,
        case_number: str = "",
        device_id: str = "device_1",
        run_adb: Optional[Callable[..., str]] = None,
        timeout: int = 30,
        log: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        self.device_root = Path(device_root)
        self.evidence_root = Path(evidence_root or self.device_root / "evidence")
        self.case_number = case_number or self.device_root.parent.parent.name
        self.device_id = device_id
        self.run_adb = run_adb
        self.timeout = timeout
        self.log = log or (lambda level, msg: None)
        self._report: Dict[str, Any] = {}
        self._storage_root: Optional[str] = None

    @property
    def report_path(self) -> Path:
        return self.device_root / REPORT_FILENAME

    def analyze(
        self,
        *,
        evidence_index: Optional[List[Dict[str, Any]]] = None,
        discovery_by_app: Optional[Dict[str, Dict[str, Any]]] = None,
        write_report: bool = True,
    ) -> Dict[str, Any]:
        """Analyze all supported messaging apps and optionally write chat_source_report.json."""
        evidence_index = evidence_index if evidence_index is not None else self._load_evidence_index()
        discovery_by_app = discovery_by_app or self._discover_all_apps()

        applications: Dict[str, Any] = {}
        for app_key in APP_KEYS:
            self.log("INFO", f"Chat source intelligence: analyzing {app_key}")
            applications[app_key] = analyze_application(
                app_key,
                evidence_index=evidence_index,
                evidence_root=self.evidence_root,
                device_root=self.device_root,
                discovery=discovery_by_app.get(app_key),
            )

        self._report = {
            "generated_at": datetime.now().isoformat(),
            "case_number": self.case_number,
            "device_id": self.device_id,
            "storage_root": self._storage_root,
            "applications": applications,
        }

        if write_report:
            self._write_report(self._report)
        return self._report

    def best_source(self, app: str) -> Optional[Dict[str, Any]]:
        self._ensure_report()
        return (self._report.get("applications") or {}).get(app, {}).get("best_source")

    def recoverability(self, app: str) -> str:
        self._ensure_report()
        return (self._report.get("applications") or {}).get(app, {}).get("recoverability", "Unavailable")

    def available_sources(self, app: str) -> List[Dict[str, Any]]:
        self._ensure_report()
        return (self._report.get("applications") or {}).get(app, {}).get("available_sources", [])

    def recommended_strategy(self, app: str) -> Dict[str, Any]:
        self._ensure_report()
        app_report = (self._report.get("applications") or {}).get(app, {})
        return app_report.get("strategy") or {
            "strategy": app_report.get("recommended_strategy", "No Strategy"),
            "reason": "No analysis available",
        }

    def load_report(self) -> Optional[Dict[str, Any]]:
        if not self.report_path.exists():
            return None
        try:
            self._report = json.loads(self.report_path.read_text(encoding="utf-8"))
            return self._report
        except (OSError, json.JSONDecodeError):
            return None

    def _ensure_report(self) -> None:
        if not self._report:
            loaded = self.load_report()
            if not loaded:
                self.analyze(write_report=False)

    def _discover_all_apps(self) -> Dict[str, Dict[str, Any]]:
        if self.run_adb is None:
            return {}
        if self._storage_root is None:
            self._storage_root = discover_storage_root(self.run_adb, timeout=self.timeout)
        results: Dict[str, Dict[str, Any]] = {}
        for app_key in APP_KEYS:
            try:
                results[app_key] = discover_app_sources(
                    self.run_adb,
                    self._storage_root,
                    app_key,
                    timeout=self.timeout,
                )
            except Exception as exc:
                self.log("WARNING", f"Discovery failed for {app_key}: {exc}")
                results[app_key] = {"sources": [], "packages": {}, "error": str(exc)}
        return results

    def _load_evidence_index(self) -> List[Dict[str, Any]]:
        path = self.device_root / "evidence_index.json"
        if not path.exists():
            return []
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            return payload if isinstance(payload, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def _write_report(self, report: Dict[str, Any]) -> None:
        self.report_path.parent.mkdir(parents=True, exist_ok=True)
        with self.report_path.open("w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2)
        self.log("INFO", f"Wrote {REPORT_FILENAME}")
