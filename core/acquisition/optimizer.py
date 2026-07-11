"""Acquisition optimizer — analyze completed runs and suggest improvements (Phase 7.9)."""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional


def analyze_acquisition(
    diagnostics: Dict[str, Any],
    evidence_index: Optional[List[Dict[str, Any]]] = None,
    skip_log: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Identify slow directories, failures, duplicates, and retries."""
    artifacts = diagnostics.get("artifacts") or []
    evidence_index = evidence_index or []
    skip_log = skip_log or []

    dir_elapsed: Dict[str, float] = defaultdict(float)
    dir_bytes: Dict[str, int] = defaultdict(int)
    failed_paths: List[Dict[str, str]] = []
    inaccessible: List[Dict[str, str]] = []
    zero_byte_files: List[str] = []
    duplicate_pulls: List[Dict[str, Any]] = []
    repeated_retries: List[Dict[str, Any]] = []

    path_counts: Counter = Counter()
    hash_counts: Counter = Counter()

    for item in artifacts:
        path = item.get("artifact_path") or ""
        parent = str(Path(path).parent) if path else "unknown"
        elapsed = float(item.get("elapsed_seconds") or 0)
        dir_elapsed[parent] += elapsed
        dir_bytes[parent] += int(item.get("bytes_transferred") or 0)

        if item.get("acquisition_attempted") and not item.get("success"):
            failed_paths.append(
                {"path": path, "reason": item.get("failure_reason") or "unknown", "collector": item.get("collector", "")}
            )
        if item.get("discovery_result") in ("empty", "inaccessible", "not_probed"):
            inaccessible.append({"path": path, "result": item.get("discovery_result", ""), "reason": item.get("failure_reason") or ""})
        if item.get("acquisition_attempted") and int(item.get("bytes_transferred") or 0) == 0 and not item.get("success"):
            zero_byte_files.append(path)
        retry = int(item.get("retry_count") or 0)
        if retry > 0:
            repeated_retries.append({"path": path, "retry_count": retry, "reason": item.get("failure_reason") or ""})

    for entry in evidence_index:
        rel = entry.get("path") or entry.get("source_path") or ""
        path_counts[rel] += 1
        digest = entry.get("sha256") or entry.get("hash") or ""
        if digest:
            hash_counts[digest] += 1

    for path, count in path_counts.items():
        if count > 1:
            duplicate_pulls.append({"path": path, "count": count, "type": "path"})
    for digest, count in hash_counts.items():
        if count > 1:
            duplicate_pulls.append({"hash": digest[:16] + "…", "count": count, "type": "hash"})

    for entry in skip_log:
        inaccessible.append({"path": entry.get("path", ""), "result": "skipped", "reason": entry.get("reason", "")})

    slow_directories = sorted(
        [{"directory": d, "elapsed_seconds": round(t, 3), "bytes": dir_bytes.get(d, 0)} for d, t in dir_elapsed.items()],
        key=lambda row: row["elapsed_seconds"],
        reverse=True,
    )[:20]

    return {
        "slow_directories": slow_directories,
        "failed_paths": failed_paths,
        "inaccessible_artifacts": inaccessible,
        "duplicate_pulls": duplicate_pulls,
        "zero_byte_files": zero_byte_files,
        "repeated_retries": repeated_retries,
    }


def generate_optimization_suggestions(analysis: Dict[str, Any]) -> List[Dict[str, str]]:
    """Turn analysis findings into investigator-facing recommendations."""
    suggestions: List[Dict[str, str]] = []

    if analysis.get("slow_directories"):
        top = analysis["slow_directories"][0]
        suggestions.append(
            {
                "category": "performance",
                "finding": f"Slow directory: {top['directory']} ({top['elapsed_seconds']}s)",
                "suggestion": "Consider Quick profile or exclude large media folders if chat-only investigation.",
            }
        )

    sandbox_failures = [
        item for item in analysis.get("failed_paths", []) if "sandbox" in (item.get("reason") or "").lower()
    ]
    if sandbox_failures:
        suggestions.append(
            {
                "category": "access",
                "finding": f"{len(sandbox_failures)} sandboxed path(s) failed",
                "suggestion": "Use Root Plugin or Forensic Agent (Phase 8) for /data/data databases.",
            }
        )

    if analysis.get("duplicate_pulls"):
        suggestions.append(
            {
                "category": "efficiency",
                "finding": f"{len(analysis['duplicate_pulls'])} duplicate evidence entries detected",
                "suggestion": "Enable resume mode to skip already-acquired files; verify collector path mapping.",
            }
        )

    if analysis.get("zero_byte_files"):
        suggestions.append(
            {
                "category": "quality",
                "finding": f"{len(analysis['zero_byte_files'])} zero-byte transfer(s)",
                "suggestion": "Re-acquire with device unlocked and apps in foreground; check ADB stability.",
            }
        )

    if analysis.get("repeated_retries"):
        suggestions.append(
            {
                "category": "stability",
                "finding": f"{len(analysis['repeated_retries'])} path(s) with retries",
                "suggestion": "Increase pull timeout or reduce concurrent large-folder pulls.",
            }
        )

    if analysis.get("inaccessible_artifacts"):
        empty = [a for a in analysis["inaccessible_artifacts"] if a.get("result") == "empty"]
        if empty:
            suggestions.append(
                {
                    "category": "coverage",
                    "finding": f"{len(empty)} empty artifact folder(s)",
                    "suggestion": "Open target apps on device before acquisition to populate caches and databases.",
                }
            )

    if not suggestions:
        suggestions.append(
            {
                "category": "quality",
                "finding": "No significant optimization issues detected",
                "suggestion": "Acquisition profile appears well matched to device capabilities.",
            }
        )

    return suggestions
