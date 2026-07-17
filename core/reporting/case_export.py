"""Export an entire forensic case inventory."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from core.reporting.evidence_export import export_evidence_csv, export_evidence_excel, export_evidence_pdf
from database.case_manager import CaseManager, get_custody_events, load_case
from database.repositories.evidence_repository import EvidenceRepository


class CaseExportService:
    """Load case metadata + evidence and write export files."""

    def __init__(self, db_path: Optional[str] = None, cases_root: Optional[str] = None) -> None:
        self.repo = EvidenceRepository(db_path)
        self.case_manager = CaseManager(cases_root=cases_root)

    def load_evidence(
        self,
        case_number: str,
        *,
        device_uid: Optional[str] = None,
        evidence_ids: Optional[List[int]] = None,
    ) -> List[Dict[str, Any]]:
        if evidence_ids:
            rows = self.repo.find_many_by_ids(evidence_ids)
            return [rows[eid] for eid in evidence_ids if eid in rows]
        return self.repo.filter(
            case_number=case_number,
            device_uid=device_uid,
            order_by="id ASC",
        )

    def export(
        self,
        case_number: str,
        path: Path,
        fmt: str,
        *,
        device_uid: Optional[str] = None,
        evidence_ids: Optional[List[int]] = None,
        title: Optional[str] = None,
    ) -> int:
        case_info = load_case(case_number) or {"case_number": case_number}
        integrity = self.case_manager.get_case_integrity(case_number)
        records = self.load_evidence(case_number, device_uid=device_uid, evidence_ids=evidence_ids)
        custody = get_custody_events(case_number, device_uid=device_uid)
        export_title = title or f"Case Export — {case_number}"
        fmt = (fmt or "csv").lower()

        if fmt == "csv":
            return export_evidence_csv(records, path)
        if fmt in {"excel", "xlsx"}:
            return export_evidence_excel(
                records,
                path,
                case_info=case_info,
                integrity=integrity,
                custody_events=custody,
            )
        if fmt == "pdf":
            return export_evidence_pdf(
                records,
                path,
                title=export_title,
                case_info=case_info,
                integrity=integrity,
            )
        raise ValueError(f"Unsupported export format: {fmt}")

    def default_export_path(self, case_number: str, fmt: str) -> Path:
        case_row = self.case_manager.load_case(case_number) or {}
        stamp = str(case_row.get("updated_at") or "export").replace(":", "-").replace(" ", "_")
        ext = {"excel": "xlsx", "xlsx": "xlsx", "pdf": "pdf"}.get(fmt.lower(), "csv")
        return self.case_manager.cases_root / case_number / "exports" / f"{case_number}_export_{stamp}.{ext}"
