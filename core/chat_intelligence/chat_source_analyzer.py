"""Analyze messaging sources per application from discovery and acquired evidence."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Set, Tuple

from core.acquisition.shell_utils import (
    FAILURE_MISSING,
    FAILURE_SANDBOX_RESTRICTED,
    classify_adb_failure,
    is_sandbox_path,
    run_shell_find_files,
    run_shell_path_exists,
)
from core.chat_intelligence.artifact_classifier import (
    ClassifiedSource,
    classify_discovery_candidate,
    classify_path,
)
from core.chat_intelligence.acquisition_strategy import recommend_strategy
from core.chat_intelligence.recoverability_engine import build_recoverability_report
from core.chat_intelligence.source_priority import rank_sources
from core.chat_acquisition.chat_source_detector import discover_whatsapp_sources
from core.messaging.instagram_config import DATABASE_FILENAMES as IG_DBS
from core.messaging.instagram_config import iter_active_packages as iter_instagram
from core.messaging.instagram_config import artifact_targets as instagram_targets
from core.messaging.messenger_config import DATABASE_FILENAMES as MSG_DBS
from core.messaging.messenger_config import iter_active_packages as iter_messenger
from core.messaging.messenger_config import artifact_targets as messenger_targets
from core.messaging.signal_config import DATABASE_FILENAMES as SIG_DBS
from core.messaging.signal_config import iter_active_packages as iter_signal
from core.messaging.signal_config import artifact_targets as signal_targets
from core.messaging.telegram_config import DATABASE_FILENAMES as TG_DBS
from core.messaging.telegram_config import iter_active_packages as iter_telegram
from core.messaging.telegram_config import artifact_targets as telegram_targets
from core.messaging.whatsapp_config import KNOWN_DATABASE_NAMES as WA_DBS


APP_KEYS: Tuple[str, ...] = ("whatsapp", "telegram", "signal", "messenger", "instagram")

APP_DISPLAY_NAMES: Dict[str, str] = {
    "whatsapp": "WhatsApp",
    "telegram": "Telegram",
    "signal": "Signal",
    "messenger": "Facebook Messenger",
    "instagram": "Instagram Direct",
}

EVIDENCE_PREFIXES: Dict[str, Tuple[str, ...]] = {
    "whatsapp": ("whatsapp_", "evidence/whatsapp"),
    "telegram": ("telegram_", "evidence/telegram"),
    "signal": ("signal_", "evidence/signal"),
    "messenger": ("messenger_", "evidence/messenger"),
    "instagram": ("instagram_", "evidence/instagram"),
}

DATABASE_NAMES: Dict[str, Tuple[str, ...]] = {
    "whatsapp": WA_DBS,
    "telegram": TG_DBS,
    "signal": SIG_DBS,
    "messenger": MSG_DBS,
    "instagram": IG_DBS,
}

TARGET_BUILDERS: Dict[str, Callable] = {
    "telegram": telegram_targets,
    "signal": signal_targets,
    "messenger": messenger_targets,
    "instagram": instagram_targets,
}

PACKAGE_ITERATORS: Dict[str, Callable[[], Iterator[Any]]] = {
    "telegram": iter_telegram,
    "signal": iter_signal,
    "messenger": iter_messenger,
    "instagram": iter_instagram,
}


def _installed_packages(run_adb: Callable[..., str], timeout: int) -> Set[str]:
    try:
        output = run_adb(["shell", "pm", "list", "packages"], timeout=timeout) or ""
        return {line.split(":", 1)[1] for line in output.splitlines() if line.strip().startswith("package:")}
    except Exception:
        return set()


def _probe_path(run_adb: Callable[..., str], path: str, timeout: int) -> Tuple[bool, int, Optional[str]]:
    if is_sandbox_path(path):
        return False, 0, FAILURE_SANDBOX_RESTRICTED
    if not run_shell_path_exists(run_adb, path, timeout):
        return False, 0, FAILURE_MISSING
    try:
        files, reason = run_shell_find_files(run_adb, path, timeout)
        if reason:
            return False, 0, reason
        return True, len(files), None
    except Exception as exc:
        return False, 0, classify_adb_failure(exc, path)


def discover_generic_app_sources(
    run_adb: Callable[..., str],
    storage_root: str,
    app_key: str,
    *,
    timeout: int = 30,
) -> Dict[str, Any]:
    """Probe artifact targets from messaging config for non-WhatsApp apps."""
    builder = TARGET_BUILDERS.get(app_key)
    iterator = PACKAGE_ITERATORS.get(app_key)
    if builder is None or iterator is None:
        return {"sources": [], "packages": {}, "total_candidates": 0, "accessible_count": 0}

    installed = _installed_packages(run_adb, timeout)
    sources: List[Dict[str, Any]] = []
    packages: Dict[str, Any] = {}

    for package in iterator():
        is_installed = package.package_name in installed
        packages[package.app_key] = {
            "installed": is_installed,
            "display_name": package.display_name,
            "package_name": package.package_name,
        }
        if not is_installed:
            continue
        for target in builder(storage_root, package):
            category = target.key
            for remote_path in target.remote_paths:
                accessible, count, reason = _probe_path(run_adb, remote_path, timeout)
                sources.append(
                    {
                        "category": category,
                        "label": target.label,
                        "remote_path": remote_path,
                        "package_name": package.package_name,
                        "app_key": package.app_key,
                        "accessible": accessible,
                        "estimated_files": count,
                        "reason_unavailable": reason,
                        "metadata": {"evidence_subfolder": target.evidence_subfolder},
                    }
                )

    return {
        "storage_root": storage_root,
        "sources": sources,
        "packages": packages,
        "total_candidates": len(sources),
        "accessible_count": sum(1 for s in sources if s.get("accessible")),
    }


def discover_app_sources(
    run_adb: Callable[..., str],
    storage_root: str,
    app_key: str,
    *,
    timeout: int = 30,
) -> Dict[str, Any]:
    if app_key == "whatsapp":
        discovery = discover_whatsapp_sources(run_adb, storage_root, timeout=timeout, include_business=True)
        filtered = [s for s in discovery.get("sources", []) if s.get("app_key") == "whatsapp"]
        return {**discovery, "sources": filtered}
    return discover_generic_app_sources(run_adb, storage_root, app_key, timeout=timeout)


def _matches_app(path: str, collector: str, app_key: str) -> bool:
    normalized = path.replace("\\", "/").lower()
    collector_lower = (collector or "").lower()
    if app_key in collector_lower:
        return True
    for prefix in EVIDENCE_PREFIXES.get(app_key, ()):
        if prefix.lower() in normalized:
            return True
    db_names = DATABASE_NAMES.get(app_key, ())
    filename = Path(path).name.lower()
    if any(name.lower() in filename for name in db_names):
        return app_key == _infer_app_from_db_name(filename)
    return False


def _infer_app_from_db_name(filename: str) -> Optional[str]:
    mapping = {
        "msgstore": "whatsapp",
        "wa.db": "whatsapp",
        "cache4": "telegram",
        "telegram": "telegram",
        "signal": "signal",
        "threads_db2": "messenger",
        "messenger": "messenger",
        "inbox": "messenger",
        "direct.db": "instagram",
        "instagram": "instagram",
    }
    for token, app in mapping.items():
        if token in filename:
            return app
    return None


def _sources_from_evidence(
    app_key: str,
    evidence_index: List[Dict[str, Any]],
    evidence_root: Path,
    device_root: Path,
) -> List[ClassifiedSource]:
    """Build classified sources from acquired evidence only."""
    results: List[ClassifiedSource] = []
    seen: Set[str] = set()

    for entry in evidence_index:
        rel_path = entry.get("path") or entry.get("destination_path") or ""
        if not rel_path or not _matches_app(rel_path, entry.get("collector") or "", app_key):
            continue
        if rel_path in seen:
            continue
        seen.add(rel_path)

        absolute = device_root / rel_path.replace("/", "\\") if not Path(rel_path).is_absolute() else Path(rel_path)
        if not absolute.exists():
            absolute = evidence_root.parent / rel_path if (evidence_root.parent / rel_path).exists() else absolute

        name = absolute.name
        category_hint = ""
        lower = rel_path.lower()
        if any(name.endswith(ext) for ext in (".jpg", ".mp4", ".opus", ".webp", ".gif")):
            category_hint = "media"
        elif "database" in lower or name.endswith((".db", "-wal", "-shm")):
            category_hint = "databases" if name.endswith(".db") else ("wal" if "-wal" in name else "shm")
        elif "export" in lower or name.endswith((".txt", ".json")):
            category_hint = "export"
        elif "crypt" in lower:
            category_hint = "backups"

        classified = classify_path(
            str(absolute),
            app_key=app_key,
            package_name=entry.get("package_name") or "",
            remote_path=entry.get("source_path") or "",
            acquired=absolute.exists(),
            available=True,
            category_hint=category_hint,
            metadata={
                "sha256": entry.get("sha256"),
                "evidence_id": entry.get("evidence_id"),
                "collector": entry.get("collector"),
            },
        )
        if classified.acquired:
            classified.reason = "Acquired during acquisition"
        results.append(classified)

    return results


def _merge_discovery(
    app_key: str,
    classified: List[ClassifiedSource],
    discovery: Optional[Dict[str, Any]],
) -> List[ClassifiedSource]:
    """Add discovery candidates not already represented in acquired evidence."""
    if not discovery:
        return classified
    known_remotes = {c.remote_path for c in classified if c.remote_path}
    known_paths = {c.path for c in classified}

    for candidate in discovery.get("sources") or []:
        if candidate.get("app_key") and candidate.get("app_key") != app_key:
            continue
        remote = candidate.get("remote_path") or ""
        if remote in known_remotes:
            continue
        item = classify_discovery_candidate(candidate)
        item.app_key = app_key
        if item.path in known_paths:
            continue
        classified.append(item)
    return classified


def analyze_application(
    app_key: str,
    *,
    evidence_index: Optional[List[Dict[str, Any]]] = None,
    evidence_root: Optional[Path] = None,
    device_root: Optional[Path] = None,
    discovery: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Analyze one messaging app and return intelligence report section."""
    evidence_index = evidence_index or []
    evidence_root = evidence_root or Path(".")
    device_root = device_root or evidence_root.parent

    classified = _sources_from_evidence(app_key, evidence_index, evidence_root, device_root)
    classified = _merge_discovery(app_key, classified, discovery)

    ranked = rank_sources(classified)
    acquired_ranked = rank_sources(classified, acquired_only=True)
    recoverability = build_recoverability_report(classified)
    strategy = recommend_strategy(app_key, classified, display_name=APP_DISPLAY_NAMES.get(app_key, app_key))

    installed = False
    if discovery:
        packages = discovery.get("packages") or {}
        pkg = packages.get(app_key) or {}
        installed = bool(pkg.get("installed"))

    return {
        "app_key": app_key,
        "display_name": APP_DISPLAY_NAMES.get(app_key, app_key),
        "installed": installed,
        "recoverability": recoverability["level"],
        "recoverability_score": recoverability["score"],
        "recoverability_detail": recoverability,
        "recommended_strategy": strategy["strategy"],
        "strategy": strategy,
        "best_source": strategy.get("best_source"),
        "available_sources": [s.to_dict() for s in classified if s.available],
        "acquired_sources": [s.to_dict() for s in classified if s.acquired],
        "sources": [s.to_dict() for s in ranked],
        "priority_ranking": [s.source_type for s in acquired_ranked] or [s.source_type for s in ranked[:6]],
    }
