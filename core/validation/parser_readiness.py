"""Parser readiness evaluation (Phase 7.8)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.validation.models import ParserReadiness
from core.validation.coverage_analyzer import BROWSER_PACKAGES

MESSAGING_PARSERS = {
    "whatsapp": "WhatsApp",
    "telegram": "Telegram",
    "signal": "Signal",
    "messenger": "Messenger",
    "instagram": "Instagram",
}

BROWSER_PARSERS = {
    "chrome": "Chrome",
    "edge": "Edge",
    "brave": "Brave",
    "samsung_internet": "Samsung Internet",
    "firefox": "Firefox",
}

SYSTEM_PARSER = {"android_system": "Android System"}


def _readiness_status(evidence_count: int, parsed_count: int, deps_missing: List[str]) -> str:
    if parsed_count > 0 and not deps_missing:
        return "Ready"
    if parsed_count > 0 or (evidence_count > 0 and not deps_missing):
        return "Partial"
    if evidence_count > 0 and deps_missing:
        return "Partial"
    return "Unavailable"


def _messaging_deps(
    app_key: str,
    capability_report: Optional[Dict[str, Any]],
    coverage_report: Optional[Dict[str, Any]],
) -> tuple[int, List[str]]:
    cap_messaging = (capability_report or {}).get("messaging") or {}
    cov_messaging = (coverage_report or {}).get("messaging") or {}
    app_cap = cap_messaging.get(app_key, {})
    app_cov = cov_messaging.get(app_key, {})

    evidence_count = 0
    missing: List[str] = []

    if app_cov.get("database"):
        evidence_count += 1
    elif app_cov.get("media"):
        evidence_count += 1
    else:
        packages = app_cap.get("packages") or {}
        primary = packages.get(app_key) or next(iter(packages.values()), {})
        targets = primary.get("targets") or {}
        any_available = any(t.get("available") for t in targets.values())
        if any_available:
            evidence_count += 1
        else:
            if not app_cap.get("installed", True):
                missing.append("application not installed")
            else:
                missing.append("database or media artifacts")

    if not app_cov.get("database") and app_cap.get("installed"):
        if "database or media artifacts" not in missing:
            missing.append("live database")

    return evidence_count, missing


def _browser_deps(
    browser_key: str,
    capability_report: Optional[Dict[str, Any]],
    coverage_report: Optional[Dict[str, Any]],
    evidence_count: int,
) -> List[str]:
    cap_browsers = (capability_report or {}).get("browsers") or {}
    browser_cap = cap_browsers.get(BROWSER_PACKAGES.get(browser_key, browser_key), {})
    if BROWSER_PACKAGES.get(browser_key, browser_key) in cap_browsers:
        browser_cap = {**browser_cap, "installed": True}
    cov_artifacts = (coverage_report or {}).get("artifacts") or {}
    browser_cov = {
        "history": (cov_artifacts.get("browser_history") or {}).get("acquired"),
        "downloads": (cov_artifacts.get("browser_downloads") or {}).get("acquired"),
    }
    missing: List[str] = []

    if not browser_cap.get("installed"):
        missing.append("browser not installed")
    elif not browser_cap.get("data_accessible") and evidence_count == 0:
        missing.append("browser profile database")
    if browser_cap.get("installed") and not browser_cov.get("history") and evidence_count == 0:
        missing.append("history database not acquired")

    return missing


def build_parser_readiness(
    capability_report: Optional[Dict[str, Any]],
    coverage_report: Optional[Dict[str, Any]],
    parser_counts: Dict[str, Dict[str, int]],
    browser_evidence_counts: Optional[Dict[str, int]] = None,
    system_summary: Optional[Dict[str, Any]] = None,
) -> List[ParserReadiness]:
    """Determine parser readiness from evidence and parse outputs."""
    browser_evidence_counts = browser_evidence_counts or {}
    system_summary = system_summary or {}
    results: List[ParserReadiness] = []

    for app_key, display in MESSAGING_PARSERS.items():
        counts = parser_counts.get(app_key, {})
        evidence_count, missing = _messaging_deps(app_key, capability_report, coverage_report)
        parsed_count = counts.get("messages", 0) + counts.get("conversations", 0)
        results.append(
            ParserReadiness(
                parser_key=app_key,
                display_name=display,
                status=_readiness_status(evidence_count, parsed_count, missing),
                missing_dependencies=missing,
                evidence_count=evidence_count,
                parsed_count=parsed_count,
            )
        )

    for browser_key, display in BROWSER_PARSERS.items():
        ev_count = browser_evidence_counts.get(browser_key, 0)
        missing = _browser_deps(browser_key, capability_report, coverage_report, ev_count)
        parsed_count = system_summary.get(f"browser_{browser_key}", 0)
        results.append(
            ParserReadiness(
                parser_key=browser_key,
                display_name=display,
                status=_readiness_status(ev_count, parsed_count, missing),
                missing_dependencies=missing,
                evidence_count=ev_count,
                parsed_count=parsed_count,
            )
        )

    system_evidence = sum(
        system_summary.get(k, 0)
        for k in ("wifi", "bluetooth", "sim", "accounts", "applications", "downloads")
    )
    system_parsed = system_summary.get("total_artifacts", 0) or system_evidence
    system_missing: List[str] = []
    if system_evidence == 0:
        system_missing.append("system artifact evidence")
    results.append(
        ParserReadiness(
            parser_key="android_system",
            display_name="Android System",
            status=_readiness_status(system_evidence, system_parsed, system_missing),
            missing_dependencies=system_missing,
            evidence_count=system_evidence,
            parsed_count=system_parsed,
        )
    )

    return results
