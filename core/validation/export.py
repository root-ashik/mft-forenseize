"""Validation report export (Phase 7.8)."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Union

from core.validation.models import ValidationReport


def export_validation_json(report: ValidationReport, output_path: Union[str, Path]) -> Path:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.as_dict(), indent=2), encoding="utf-8")
    return path


def export_validation_csv(report: ValidationReport, output_path: Union[str, Path]) -> Path:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    rows = []

    rows.append({"section": "summary", "key": "case_number", "value": report.case_number})
    rows.append({"section": "summary", "key": "device_uid", "value": report.device_uid})
    rows.append({"section": "summary", "key": "overall_coverage_percent", "value": report.overall_coverage_percent})

    for score in report.coverage_scores:
        rows.append(
            {
                "section": "coverage",
                "key": score.domain,
                "discovered": score.discovered,
                "acquired": score.acquired,
                "value": score.percentage,
            }
        )

    for item in report.missing_artifacts:
        rows.append(
            {
                "section": "missing_artifact",
                "application": item.application,
                "artifact_name": item.artifact_name,
                "status": item.status,
                "reason": item.reason,
                "acquisition_method_attempted": item.acquisition_method_attempted,
                "recommended_next_step": item.recommended_next_step,
            }
        )

    for chat in report.chat_recoverability:
        rows.append({"section": "recoverability", **chat.as_dict()})

    for parser in report.parser_readiness:
        rows.append(
            {
                "section": "parser_readiness",
                "parser_key": parser.parser_key,
                "display_name": parser.display_name,
                "status": parser.status,
                "missing_dependencies": "; ".join(parser.missing_dependencies),
                "evidence_count": parser.evidence_count,
                "parsed_count": parser.parsed_count,
            }
        )

    fieldnames = sorted({key for row in rows for key in row.keys()})
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    return path
