"""Evidence record persistence backed by the shared SQLite database.

Moved here (unchanged behavior) from ``core/evidence_manager.py`` as part
of the Phase 1 architecture cleanup. ``core/evidence_manager.py`` now
re-exports everything from this module for backward compatibility.

As of Phase 3.1, all raw SQL against the ``evidence`` table lives in
:class:`database.repositories.evidence_repository.EvidenceRepository`;
this class computes the forensic metadata (hashes, stat times, MIME type,
artifact kind, resolved case/device IDs) and delegates persistence to
that repository, keeping its own public API/signatures unchanged.
"""

from __future__ import annotations

import mimetypes
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from core.evidence.classifier import EvidenceClassifier
from core.hashing.engine import hash_file_dual
from database.case_manager import get_device_record, load_case
from database.mft_database import MFTDatabase, get_db
from database.repositories.evidence_repository import EvidenceRepository

PathLike = Union[str, Path]


class EvidenceManager:
    """Registers acquired files as evidence rows and queries them back."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()
        self.repository = EvidenceRepository(db_path)

    def _connect(self):
        return self.db._connect()

    def _safe_stat(self, path: Path) -> Dict[str, Any]:
        stat_result = path.stat()
        return {
            "size": stat_result.st_size,
            "created_time": datetime.fromtimestamp(stat_result.st_ctime).strftime("%Y-%m-%d %H:%M:%S"),
            "modified_time": datetime.fromtimestamp(stat_result.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            "accessed_time": datetime.fromtimestamp(stat_result.st_atime).strftime("%Y-%m-%d %H:%M:%S"),
        }

    def _infer_file_type(self, path: Path) -> str:
        suffix = path.suffix.lower().lstrip(".")
        if not suffix:
            return "file"
        return suffix

    def _resolve_case_and_device_ids(self, case_number: str, device_uid: str) -> Dict[str, Optional[int]]:
        """Best-effort lookup of the numeric case/device IDs for a (case, device) pair.

        Returns ``{"case_id": None, "device_id": None}`` when the case or
        device hasn't been created through ``CaseManager`` yet (e.g. ad
        hoc test fixtures), so registration never fails just because the
        FK-style companion columns can't be resolved.
        """
        case_row = load_case(case_number)
        case_id = case_row["case_id"] if case_row else None

        device_id: Optional[int] = None
        if case_row:
            device_row = get_device_record(case_number, device_uid)
            device_id = device_row["device_id"] if device_row else None

        return {"case_id": case_id, "device_id": device_id}

    def register_file(
        self,
        case_number: str,
        device_uid: str,
        file_path: PathLike,
        sha256: Optional[str] = None,
        md5: Optional[str] = None,
        size: Optional[int] = None,
        acquired_time: Optional[str] = None,
        category: Optional[str] = None,
        source_path: Optional[str] = None,
        collector_name: Optional[str] = None,
        acquisition_status: Optional[str] = "acquired",
        artifact_type: Optional[str] = None,
        mime_type: Optional[str] = None,
        integrity_status: Optional[str] = None,
        deleted_flag: Optional[bool] = None,
        recovered_flag: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Insert or update an evidence row for ``file_path`` and return it.

        ``category``, ``source_path``, ``collector_name``, and
        ``acquisition_status`` are the Phase 2 chain-of-custody metadata
        fields; ``artifact_type``, ``mime_type``, and ``integrity_status``
        are Phase 3.1 additions. All are optional -- omitted values are
        either auto-computed from the file itself (artifact type, MIME
        type) or left ``None`` -- so existing callers (and
        ``tests/test_evidence_manager.py``) keep working unchanged.
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")

        stat_info = self._safe_stat(path)
        if sha256 is None or md5 is None:
            sha256, md5, _computed_size = hash_file_dual(path)
            if size is None:
                size = _computed_size

        if size is None:
            size = stat_info["size"]

        acquired_time = acquired_time or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        extension = self._infer_file_type(path)
        artifact_type = artifact_type or EvidenceClassifier.detect_file_kind(path)
        mime_type = mime_type or mimetypes.guess_type(str(path))[0]
        resolved_ids = self._resolve_case_and_device_ids(case_number, device_uid)

        fields: Dict[str, Any] = {
            "case_number": case_number,
            "device_uid": device_uid,
            "case_id": resolved_ids["case_id"],
            "device_id": resolved_ids["device_id"],
            "filename": path.name,
            "path": str(path),
            "destination_path": str(path),
            "size": size,
            "sha256": sha256,
            "md5": md5,
            "created_time": stat_info["created_time"],
            "modified_time": stat_info["modified_time"],
            "accessed_time": stat_info["accessed_time"],
            "acquired_time": acquired_time,
            "file_type": extension,
            "extension": extension,
            "artifact_type": artifact_type,
            "mime_type": mime_type,
            "category": category,
            "source_path": source_path,
            "collector_name": collector_name,
            "acquisition_status": acquisition_status,
            "integrity_status": integrity_status,
            "deleted_flag": 1 if deleted_flag else 0,
            "recovered_flag": 1 if recovered_flag else 0,
        }

        existing = self.repository.find_by_case_and_path(case_number, device_uid, str(path))
        if existing:
            return self.repository.update(existing["id"], fields)
        return self.repository.insert(fields)

    def build_fields_from_file(
        self,
        case_number: str,
        device_uid: str,
        file_path: PathLike,
        *,
        sha256: Optional[str] = None,
        md5: Optional[str] = None,
        size: Optional[int] = None,
        category: Optional[str] = None,
        source_path: Optional[str] = None,
        collector_name: Optional[str] = None,
        acquisition_status: Optional[str] = "acquired",
        deleted_flag: Optional[bool] = None,
        recovered_flag: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Build an evidence row dict without persisting (Phase 7.6 batch registration)."""
        path = Path(file_path)
        stat_info = self._safe_stat(path)
        if sha256 is None or md5 is None:
            sha256, md5, computed_size = hash_file_dual(path)
            if size is None:
                size = computed_size
        if size is None:
            size = stat_info["size"]
        extension = self._infer_file_type(path)
        resolved_ids = self._resolve_case_and_device_ids(case_number, device_uid)
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "case_id": resolved_ids["case_id"],
            "device_id": resolved_ids["device_id"],
            "filename": path.name,
            "path": str(path),
            "destination_path": str(path),
            "size": size,
            "sha256": sha256,
            "md5": md5,
            "created_time": stat_info["created_time"],
            "modified_time": stat_info["modified_time"],
            "accessed_time": stat_info["accessed_time"],
            "acquired_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "file_type": extension,
            "extension": extension,
            "artifact_type": EvidenceClassifier.detect_file_kind(path),
            "mime_type": mimetypes.guess_type(str(path))[0],
            "category": category,
            "source_path": source_path,
            "collector_name": collector_name,
            "acquisition_status": acquisition_status,
            "deleted_flag": 1 if deleted_flag else 0,
            "recovered_flag": 1 if recovered_flag else 0,
        }

    def register_files_batch(self, rows: List[Dict[str, Any]]) -> int:
        """Persist many evidence rows in one transaction."""
        return self.repository.upsert_many(rows)

    def register_directory(
        self,
        case_number: str,
        device_uid: str,
        directory_path: PathLike,
    ) -> List[Dict[str, Any]]:
        """Register every file under ``directory_path`` as evidence."""
        directory = Path(directory_path)
        if not directory.exists():
            raise FileNotFoundError(f"Directory not found: {directory}")

        registered: List[Dict[str, Any]] = []
        for file_path in sorted(directory.rglob("*")):
            if file_path.is_file():
                registered.append(self.register_file(case_number, device_uid, file_path))
        return registered

    def get_evidence(self, evidence_id: int) -> Optional[Dict[str, Any]]:
        return self.repository.find_by_id(evidence_id)

    def get_evidence_by_case(self, case_number: str) -> List[Dict[str, Any]]:
        return self.repository.filter(case_number=case_number)

    def get_evidence_by_device(self, case_number: str, device_uid: str) -> List[Dict[str, Any]]:
        return self.repository.filter(case_number=case_number, device_uid=device_uid)

    def get_evidence_count(self, case_number: Optional[str] = None, device_uid: Optional[str] = None) -> int:
        return self.repository.count(case_number=case_number, device_uid=device_uid)


evidence_manager = EvidenceManager()


def register_file(
    case_number: str,
    device_uid: str,
    file_path: PathLike,
    sha256: Optional[str] = None,
    md5: Optional[str] = None,
    size: Optional[int] = None,
    acquired_time: Optional[str] = None,
    category: Optional[str] = None,
    source_path: Optional[str] = None,
    collector_name: Optional[str] = None,
    acquisition_status: Optional[str] = "acquired",
    artifact_type: Optional[str] = None,
    mime_type: Optional[str] = None,
    integrity_status: Optional[str] = None,
) -> Dict[str, Any]:
    return evidence_manager.register_file(
        case_number,
        device_uid,
        file_path,
        sha256=sha256,
        md5=md5,
        size=size,
        acquired_time=acquired_time,
        category=category,
        source_path=source_path,
        collector_name=collector_name,
        acquisition_status=acquisition_status,
        artifact_type=artifact_type,
        mime_type=mime_type,
        integrity_status=integrity_status,
    )


def register_directory(case_number: str, device_uid: str, directory_path: PathLike) -> List[Dict[str, Any]]:
    return evidence_manager.register_directory(case_number, device_uid, directory_path)


def get_evidence_by_case(case_number: str) -> List[Dict[str, Any]]:
    return evidence_manager.get_evidence_by_case(case_number)


def get_evidence_by_device(case_number: str, device_uid: str) -> List[Dict[str, Any]]:
    return evidence_manager.get_evidence_by_device(case_number, device_uid)


def get_evidence_count(case_number: Optional[str] = None, device_uid: Optional[str] = None) -> int:
    return evidence_manager.get_evidence_count(case_number=case_number, device_uid=device_uid)
