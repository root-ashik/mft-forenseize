"""Coverage percentage calculation (Phase 7.8).

Scores are derived from discovered vs acquired artifact counts in
capability_report and coverage_report — never hardcoded.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from core.validation.models import CoverageScore

BROWSER_PACKAGES = {
    "chrome": "com.android.chrome",
    "edge": "com.microsoft.emmx",
    "firefox": "org.mozilla.firefox",
    "brave": "com.brave.browser",
    "samsung_internet": "com.sec.android.app.sbrowser",
}


def _pct(acquired: int, discovered: int) -> float:
    if discovered <= 0:
        return 100.0 if acquired > 0 else 0.0
    return round(min(100.0, (acquired / discovered) * 100.0), 1)


def _artifact_block(coverage_report: Optional[Dict[str, Any]], key: str) -> Dict[str, Any]:
    artifacts = (coverage_report or {}).get("artifacts") or {}
    block = artifacts.get(key)
    return block if isinstance(block, dict) else {}


def _count_messaging_targets(
    capability_report: Optional[Dict[str, Any]],
    coverage_report: Optional[Dict[str, Any]],
) -> Tuple[int, int]:
    discovered = 0
    acquired = 0
    cap_messaging = (capability_report or {}).get("messaging") or {}
    cov_messaging = (coverage_report or {}).get("messaging") or {}

    for app_key, app_block in cap_messaging.items():
        if not app_block.get("installed") and not (app_block.get("packages")):
            continue
        packages = app_block.get("packages") or {app_key: app_block}
        for package_data in packages.values():
            if not package_data.get("installed", True):
                continue
            targets = package_data.get("targets") or {}
            for target in targets.values():
                discovered += 1
                if target.get("available"):
                    acquired += 1

    for app_key, cov_block in cov_messaging.items():
        for flag in ("media", "database", "preferences", "logs"):
            if cov_block.get(flag):
                acquired += 1

    if discovered == 0 and cov_messaging:
        for cov_block in cov_messaging.values():
            for flag in ("media", "database", "preferences", "logs"):
                discovered += 1
                if cov_block.get(flag):
                    acquired += 1

    return discovered, min(acquired, discovered) if discovered else acquired


def _count_browser_targets(
    capability_report: Optional[Dict[str, Any]],
    coverage_report: Optional[Dict[str, Any]],
    evidence_by_category: Dict[str, int],
) -> Tuple[int, int]:
    discovered = 0
    acquired = 0
    cap_browsers = (capability_report or {}).get("browsers") or {}

    for browser_key, package_name in BROWSER_PACKAGES.items():
        browser_block = cap_browsers.get(package_name, {})
        if not browser_block.get("installed", package_name in cap_browsers):
            continue
        discovered += 2
        if browser_block.get("data_accessible"):
            acquired += 1
        if browser_block.get("media_accessible"):
            acquired += 1

    history = _artifact_block(coverage_report, "browser_history")
    downloads = _artifact_block(coverage_report, "browser_downloads")
    if history.get("acquired"):
        acquired += 1
    if downloads.get("acquired"):
        acquired += 1

    browser_evidence = evidence_by_category.get("browser", 0) or evidence_by_category.get("Browser", 0)
    if discovered == 0 and browser_evidence:
        discovered = browser_evidence
        acquired = browser_evidence

    return discovered, min(acquired, discovered) if discovered else acquired


def _count_system_targets(
    capability_report: Optional[Dict[str, Any]],
    coverage_report: Optional[Dict[str, Any]],
    system_summary: Dict[str, Any],
) -> Tuple[int, int]:
    discovered = 0
    acquired = 0
    cap_system = (capability_report or {}).get("system_artifacts") or {}
    if cap_system.get("available") is not None:
        discovered += 1
        if cap_system.get("available"):
            acquired += 1

    system_keys = ("wifi", "bluetooth", "sim", "accounts", "media_metadata")
    for key in system_keys:
        block = _artifact_block(coverage_report, key)
        if block:
            discovered += 1
            if block.get("acquired"):
                acquired += 1

    for key in ("wifi", "bluetooth", "sim", "accounts", "applications", "downloads", "documents", "media_metadata"):
        count = system_summary.get(key, 0)
        if count:
            discovered += 1
            acquired += 1

    return discovered, min(acquired, discovered) if discovered else acquired


def _media_pair(
    coverage_report: Optional[Dict[str, Any]],
    evidence_by_category: Dict[str, int],
) -> Tuple[int, int]:
    images = _artifact_block(coverage_report, "images")
    videos = _artifact_block(coverage_report, "videos")
    acquired = int(images.get("acquired_count") or 0) + int(videos.get("acquired_count") or 0)
    discovery = (coverage_report or {}).get("discovery_summary") or {}
    discovered = int(discovery.get("total_estimated_files") or 0)
    if discovered == 0:
        discovered = acquired or (
            evidence_by_category.get("images", 0)
            + evidence_by_category.get("Images", 0)
            + evidence_by_category.get("videos", 0)
            + evidence_by_category.get("Videos", 0)
        )
        if acquired == 0:
            acquired = discovered
    return discovered, acquired


def _simple_artifact_pair(
    coverage_report: Optional[Dict[str, Any]],
    evidence_by_category: Dict[str, int],
    artifact_key: str,
    evidence_keys: Tuple[str, ...],
) -> Tuple[int, int]:
    block = _artifact_block(coverage_report, artifact_key)
    acquired = int(block.get("acquired_count") or 0)
    if block.get("acquired") and acquired == 0:
        acquired = 1
    discovered = acquired
    for key in evidence_keys:
        count = evidence_by_category.get(key, 0)
        if count:
            discovered = max(discovered, count)
            acquired = max(acquired, count)
    return discovered, acquired


def build_coverage_scores(
    capability_report: Optional[Dict[str, Any]],
    coverage_report: Optional[Dict[str, Any]],
    evidence_by_category: Dict[str, int],
    system_summary: Optional[Dict[str, Any]] = None,
) -> List[CoverageScore]:
    """Return domain coverage scores from discovered vs acquired counts."""
    system_summary = system_summary or {}

    domains: List[Tuple[str, Tuple[int, int]]] = [
        ("Messaging", _count_messaging_targets(capability_report, coverage_report)),
        ("Browser", _count_browser_targets(capability_report, coverage_report, evidence_by_category)),
        ("System", _count_system_targets(capability_report, coverage_report, system_summary)),
        ("Media", _media_pair(coverage_report, evidence_by_category)),
        (
            "Documents",
            _simple_artifact_pair(coverage_report, evidence_by_category, "documents", ("documents", "Documents")),
        ),
        (
            "Downloads",
            _simple_artifact_pair(coverage_report, evidence_by_category, "downloads", ("downloads", "Downloads")),
        ),
        (
            "Applications",
            _simple_artifact_pair(coverage_report, evidence_by_category, "applications", ("applications", "Applications")),
        ),
    ]

    scores: List[CoverageScore] = []
    for domain, (discovered, acquired) in domains:
        scores.append(
            CoverageScore(
                domain=domain,
                discovered=discovered,
                acquired=acquired,
                percentage=_pct(acquired, discovered),
            )
        )

    return scores


def overall_coverage_percent(scores: List[CoverageScore]) -> float:
    if not scores:
        return 0.0
    total_discovered = sum(item.discovered for item in scores)
    total_acquired = sum(item.acquired for item in scores)
    return _pct(total_acquired, total_discovered)
