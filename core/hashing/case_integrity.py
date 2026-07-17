"""Case-level integrity digests derived from the evidence inventory."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from database.repositories.evidence_repository import EvidenceRepository


def _manifest_line(record: Dict[str, Any]) -> str:
    return (
        f"{record.get('sha256') or ''}|"
        f"{record.get('md5') or ''}|"
        f"{record.get('path') or record.get('destination_path') or ''}|"
        f"{int(record.get('size') or 0)}\n"
    )


def build_integrity_from_records(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute aggregate MD5 and SHA-1 for a sorted evidence inventory."""
    md5 = hashlib.md5()
    sha1 = hashlib.sha1()
    total_bytes = 0
    sorted_rows = sorted(
        records,
        key=lambda row: (str(row.get("path") or row.get("destination_path") or ""), int(row.get("id") or 0)),
    )
    for row in sorted_rows:
        md5.update(_manifest_line(row).encode("utf-8"))
        sha1.update(_manifest_line(row).encode("utf-8"))
        total_bytes += int(row.get("size") or 0)
    return {
        "case_md5": md5.hexdigest(),
        "case_sha1": sha1.hexdigest(),
        "evidence_count": len(sorted_rows),
        "total_bytes": total_bytes,
        "computed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def compute_case_integrity(
    case_number: str,
    *,
    device_uid: Optional[str] = None,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Load all evidence for a case and return integrity digests."""
    repo = EvidenceRepository(db_path)
    records = repo.filter(
        case_number=case_number,
        device_uid=device_uid,
        order_by="path ASC, id ASC",
    )
    integrity = build_integrity_from_records(records)
    integrity["case_number"] = case_number
    if device_uid:
        integrity["device_uid"] = device_uid
    return integrity


def read_integrity_from_case_json(case_json_path: Path) -> Dict[str, Any]:
    if not case_json_path.is_file():
        return {}
    try:
        payload = json.loads(case_json_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    integrity = payload.get("integrity")
    return dict(integrity) if isinstance(integrity, dict) else {}


def merge_integrity_into_case_json(case_json_path: Path, integrity: Dict[str, Any]) -> Dict[str, Any]:
    """Persist integrity block into ``case.json`` and return the merged payload."""
    payload: Dict[str, Any] = {}
    if case_json_path.is_file():
        try:
            payload = json.loads(case_json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            payload = {}
    payload["integrity"] = dict(integrity)
    payload["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    case_json_path.parent.mkdir(parents=True, exist_ok=True)
    with case_json_path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
    return payload
