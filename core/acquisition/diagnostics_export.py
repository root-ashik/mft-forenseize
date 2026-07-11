"""Export acquisition diagnostics to JSON and CSV (Phase 7.9)."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Dict, Union


def export_diagnostics_json(report: Dict[str, Any], output_path: Union[str, Path]) -> Path:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return path


def export_diagnostics_csv(report: Dict[str, Any], output_path: Union[str, Path]) -> Path:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows: list[Dict[str, Any]] = []

    for key, value in report.items():
        if key in ("artifacts", "chat_diagnostics", "optimization_suggestions"):
            continue
        if not isinstance(value, (dict, list)):
            rows.append({"section": "summary", "key": key, "value": value})

    for artifact in report.get("artifacts") or []:
        rows.append({"section": "artifact", **artifact})

    for chat in report.get("chat_diagnostics") or []:
        rows.append({"section": "chat", **chat})

    for suggestion in report.get("optimization_suggestions") or []:
        rows.append({"section": "optimization", **suggestion})

    perf = report.get("performance_metrics") or {}
    for key, value in perf.items():
        if not isinstance(value, dict):
            rows.append({"section": "performance", "key": key, "value": value})

    fieldnames = sorted({k for row in rows for k in row.keys()})
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path
