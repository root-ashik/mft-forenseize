"""Resolve device UID for a case from disk, database, and evidence records."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from database.case_manager import case_manager, load_case
from database.mft_database import get_db
from database.repositories.evidence_repository import EvidenceRepository


def _cases_root() -> Path:
    return case_manager.cases_root


def discover_device_uids(
    case_number: str,
    *,
    db_path: Optional[str] = None,
) -> List[str]:
    """Collect device UIDs from on-disk folders, the devices table, and evidence rows."""
    discovered: List[str] = []
    seen: set[str] = set()

    def _add(uid: str) -> None:
        if uid and uid not in seen:
            seen.add(uid)
            discovered.append(uid)

    case_root = _cases_root() / case_number
    devices_dir = case_root / "devices"
    if devices_dir.is_dir():
        for child in sorted(devices_dir.iterdir()):
            if child.is_dir():
                _add(child.name)

    case_row = load_case(case_number)
    if case_row:
        try:
            with get_db()._connect() as conn:
                rows = conn.execute(
                    "SELECT device_uid FROM devices WHERE case_id = ? ORDER BY created_at",
                    (case_row["case_id"],),
                ).fetchall()
            for row in rows:
                _add(row["device_uid"])
        except Exception:
            pass

    try:
        repository = EvidenceRepository(db_path)
        for uid in repository.list_distinct_device_uids(case_number):
            _add(uid)
    except Exception:
        pass

    return discovered


def resolve_device_uid(
    case_number: str,
    preferred: Optional[str] = None,
    *,
    db_path: Optional[str] = None,
) -> Optional[str]:
    """Pick the best device UID for a case when the live device is disconnected."""
    if preferred:
        preferred_root = _cases_root() / case_number / "devices" / preferred
        if preferred_root.is_dir():
            return preferred

    candidates = discover_device_uids(case_number, db_path=db_path)
    if preferred and preferred in candidates:
        return preferred
    if len(candidates) == 1:
        return candidates[0]
    if preferred:
        return preferred
    if candidates:
        return candidates[0]
    return None
