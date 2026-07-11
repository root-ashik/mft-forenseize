"""Missing artifact detection (Phase 7.8)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.validation.artifact_catalog import (
    BROWSER_APPS,
    MESSAGING_APPS,
    SYSTEM_ARTIFACTS,
    _find_target,
    _recommended_next_step,
)
from core.validation.coverage_analyzer import BROWSER_PACKAGES
from core.validation.models import MissingArtifact


def _sidecar_status(target: Dict[str, Any], sidecar: str) -> tuple[bool, str]:
    sidecars = target.get("sidecars") or []
    if isinstance(sidecars, list):
        for entry in sidecars:
            path = str(entry.get("path") or "").lower()
            if sidecar in path or f".db-{sidecar}" in path:
                if entry.get("accessible"):
                    return True, "available"
                return False, entry.get("reason_unavailable") or f"{sidecar.upper()} not accessible"
    if target.get("wal_shm"):
        return False, f"{sidecar.upper()} sidecars not accessible"
    return False, f"{sidecar.upper()} not detected in capability scan"


def _analyze_messaging_artifact(
    app_key: str,
    spec: Dict[str, str],
    app_capability: Dict[str, Any],
    app_coverage: Dict[str, Any],
) -> MissingArtifact:
    display = app_key.replace("_", " ").title()
    packages = app_capability.get("packages") or {}
    primary = packages.get(app_key) or next(iter(packages.values()), {})
    targets = primary.get("targets") or {}
    target = _find_target(targets, spec["target"])

    sidecar = spec.get("sidecar")
    if sidecar:
        acquired, reason = _sidecar_status(target, sidecar)
        discovered = bool(target.get("paths") or target.get("available") is not None)
        status = "Acquired" if acquired else ("Missing" if discovered else "Not Discovered")
        if not discovered:
            reason = "target path not discovered"
    else:
        discovered = bool(target.get("paths") or target.get("available") is not None)
        cap_available = bool(target.get("available"))
        cov_key = spec.get("coverage", "")
        cov_acquired = bool(app_coverage.get(cov_key)) if cov_key else cap_available
        acquired = cap_available and cov_acquired if discovered else cov_acquired
        if not discovered and not app_capability.get("installed"):
            status = "Not Applicable"
            reason = "application not installed"
        elif acquired:
            status = "Acquired"
            reason = app_coverage.get("reason") or "artifact acquired"
        elif cap_available and not cov_acquired:
            status = "Missing"
            reason = app_coverage.get("reason") or "discovered but not acquired"
        elif not cap_available and discovered:
            status = "Missing"
            reason = target.get("reason") or app_coverage.get("reason") or "path inaccessible"
        else:
            status = "Missing"
            reason = target.get("reason") or app_coverage.get("reason") or "not discovered"

    return MissingArtifact(
        application=display,
        artifact_name=spec["name"],
        status=status,
        reason=reason or "unknown",
        acquisition_method_attempted=spec.get("method", "messaging_collector"),
        recommended_next_step=_recommended_next_step(reason, spec["name"]),
    )


def _analyze_browser_artifact(
    spec: Dict[str, str],
    browser_capability: Dict[str, Any],
    browser_coverage: Dict[str, Any],
) -> MissingArtifact:
    key = spec["key"]
    installed = browser_capability.get("installed", False)
    data_ok = browser_capability.get("data_accessible", False)
    media_ok = browser_capability.get("media_accessible", False)
    cov_history = browser_coverage.get("history", False)
    cov_downloads = browser_coverage.get("downloads", False)

    if not installed:
        return MissingArtifact(
            application=spec["name"],
            artifact_name="Browser data",
            status="Not Applicable",
            reason="browser not installed",
            acquisition_method_attempted=spec["method"],
            recommended_next_step="Verify browser installation on device",
        )

    acquired = (data_ok and cov_history) or (media_ok and cov_downloads) or cov_history or cov_downloads
    if acquired:
        status = "Acquired"
        reason = "browser artifacts acquired"
    elif data_ok or media_ok:
        status = "Missing"
        reason = browser_coverage.get("reason") or "discovered but not fully acquired"
    else:
        status = "Missing"
        reason = browser_capability.get("reason") or "browser sandbox inaccessible"

    return MissingArtifact(
        application=spec["name"],
        artifact_name="Browser data",
        status=status,
        reason=reason,
        acquisition_method_attempted=spec["method"],
        recommended_next_step=_recommended_next_step(reason, "browser"),
    )


def _analyze_system_artifact(
    spec: Dict[str, str],
    system_capability: Dict[str, Any],
    system_coverage: Dict[str, Any],
    system_summary: Dict[str, Any],
) -> MissingArtifact:
    key = spec["key"]
    global_available = system_capability.get("available")
    cap_val = system_capability.get(key)
    cov_val = system_coverage.get(key)
    summary_count = system_summary.get(key, 0) or system_summary.get(f"{key}_count", 0)

    discovered = cap_val is not None or cov_val is not None or summary_count or global_available is not None
    if isinstance(cap_val, dict):
        cap_ok = bool(cap_val.get("available"))
    elif cap_val is not None:
        cap_ok = bool(cap_val)
    else:
        cap_ok = bool(global_available)
    cov_ok = bool(cov_val) if cov_val is not None else False
    acquired = cap_ok or cov_ok or bool(summary_count)

    if not discovered:
        status = "Not Discovered"
        reason = "system artifact not probed"
    elif acquired:
        status = "Acquired"
        reason = "artifact present in acquisition or system parse"
    else:
        status = "Missing"
        reason = "artifact not acquired"

    return MissingArtifact(
        application="System",
        artifact_name=spec["name"],
        status=status,
        reason=reason,
        acquisition_method_attempted=spec["method"],
        recommended_next_step=_recommended_next_step(reason, spec["name"]),
    )


def analyze_missing_artifacts(
    capability_report: Optional[Dict[str, Any]],
    coverage_report: Optional[Dict[str, Any]],
    system_summary: Optional[Dict[str, Any]] = None,
) -> List[MissingArtifact]:
    """Identify missing artifacts per supported application."""
    system_summary = system_summary or {}
    cap_messaging = (capability_report or {}).get("messaging") or {}
    cov_messaging = (coverage_report or {}).get("messaging") or {}
    cap_browsers = (capability_report or {}).get("browsers") or {}
    cap_system = (capability_report or {}).get("system_artifacts") or {}
    cov_artifacts = (coverage_report or {}).get("artifacts") or {}

    results: List[MissingArtifact] = []

    for app_key, specs in MESSAGING_APPS.items():
        app_cap = cap_messaging.get(app_key, {})
        app_cov = cov_messaging.get(app_key, {})
        for spec in specs:
            results.append(_analyze_messaging_artifact(app_key, spec, app_cap, app_cov))

    browser_history = cov_artifacts.get("browser_history") or {}
    browser_downloads = cov_artifacts.get("browser_downloads") or {}
    browser_cov = {
        "history": browser_history.get("acquired"),
        "downloads": browser_downloads.get("acquired"),
        "reason": browser_history.get("reason") or browser_downloads.get("reason"),
    }
    for spec in BROWSER_APPS:
        package = BROWSER_PACKAGES.get(spec["key"], spec["key"])
        browser_cap = cap_browsers.get(package, {})
        if package in cap_browsers:
            browser_cap = {**browser_cap, "installed": True}
        results.append(_analyze_browser_artifact(spec, browser_cap, browser_cov))

    for spec in SYSTEM_ARTIFACTS:
        cov_system = cov_artifacts.get(spec["key"]) or {}
        if isinstance(cov_system, dict) and "acquired" in cov_system:
            cov_system = {spec["key"]: cov_system.get("acquired")}
        elif isinstance(cov_system, dict) and cov_system.get("acquired_count"):
            cov_system = {spec["key"]: True}
        else:
            cov_system = {spec["key"]: bool(cov_system.get("acquired")) if isinstance(cov_system, dict) else cov_system}
        results.append(_analyze_system_artifact(spec, cap_system, cov_system, system_summary))

    return results
