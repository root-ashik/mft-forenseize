import hashlib
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from database.mft_database import MFTDatabase, get_db


class EvidenceManager:
    def __init__(self, db_path: Optional[str] = None):
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self):
        return self.db._connect()

    def _safe_stat(self, path: Path) -> Dict[str, Any]:
        stat_result = path.stat()
        return {
            "size": stat_result.st_size,
            "created_time": datetime.fromtimestamp(stat_result.st_ctime).strftime("%Y-%m-%d %H:%M:%S"),
            "modified_time": datetime.fromtimestamp(stat_result.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        }

    def _infer_file_type(self, path: Path) -> str:
        suffix = path.suffix.lower().lstrip(".")
        if not suffix:
            return "file"
        return suffix

    def register_file(
        self,
        case_number: str,
        device_uid: str,
        file_path: str | Path,
        sha256: Optional[str] = None,
        md5: Optional[str] = None,
        size: Optional[int] = None,
        acquired_time: Optional[str] = None,
    ) -> Dict[str, Any]:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")

        stat_info = self._safe_stat(path)
        if sha256 is None or md5 is None:
            file_bytes = path.read_bytes()
            sha256 = hashlib.sha256(file_bytes).hexdigest()
            md5 = hashlib.md5(file_bytes).hexdigest()

        if size is None:
            size = stat_info["size"]

        acquired_time = acquired_time or datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        conn = self._connect()
        try:
            existing = conn.execute(
                "SELECT id FROM evidence WHERE case_number = ? AND device_uid = ? AND path = ?",
                (case_number, device_uid, str(path)),
            ).fetchone()

            if existing:
                conn.execute(
                    """
                    UPDATE evidence
                    SET filename = ?, size = ?, sha256 = ?, md5 = ?, created_time = ?, modified_time = ?, acquired_time = ?, file_type = ?
                    WHERE id = ?
                    """,
                    (
                        path.name,
                        size,
                        sha256,
                        md5,
                        stat_info["created_time"],
                        stat_info["modified_time"],
                        acquired_time,
                        self._infer_file_type(path),
                        existing["id"],
                    ),
                )
                record_id = existing["id"]
            else:
                cursor = conn.execute(
                    """
                    INSERT INTO evidence (
                        case_number, device_uid, filename, path, size, sha256, md5, created_time, modified_time, acquired_time, file_type
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        case_number,
                        device_uid,
                        path.name,
                        str(path),
                        size,
                        sha256,
                        md5,
                        stat_info["created_time"],
                        stat_info["modified_time"],
                        acquired_time,
                        self._infer_file_type(path),
                    ),
                )
                record_id = cursor.lastrowid
            conn.commit()
        finally:
            conn.close()

        return self.get_evidence(record_id)

    def register_directory(
        self,
        case_number: str,
        device_uid: str,
        directory_path: str | Path,
    ) -> List[Dict[str, Any]]:
        directory = Path(directory_path)
        if not directory.exists():
            raise FileNotFoundError(f"Directory not found: {directory}")

        registered: List[Dict[str, Any]] = []
        for file_path in sorted(directory.rglob("*")):
            if file_path.is_file():
                registered.append(self.register_file(case_number, device_uid, file_path))
        return registered

    def get_evidence(self, evidence_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM evidence WHERE id = ?", (evidence_id,)).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def get_evidence_by_case(self, case_number: str) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM evidence WHERE case_number = ? ORDER BY acquired_time DESC", (case_number,)).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def get_evidence_by_device(self, case_number: str, device_uid: str) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM evidence WHERE case_number = ? AND device_uid = ? ORDER BY acquired_time DESC",
                (case_number, device_uid),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def get_evidence_count(self, case_number: Optional[str] = None, device_uid: Optional[str] = None) -> int:
        conn = self._connect()
        try:
            if case_number and device_uid:
                row = conn.execute(
                    "SELECT COUNT(*) AS count FROM evidence WHERE case_number = ? AND device_uid = ?",
                    (case_number, device_uid),
                ).fetchone()
                return int(row["count"])

            if case_number:
                row = conn.execute("SELECT COUNT(*) AS count FROM evidence WHERE case_number = ?", (case_number,)).fetchone()
                return int(row["count"])

            row = conn.execute("SELECT COUNT(*) AS count FROM evidence").fetchone()
            return int(row["count"])
        finally:
            conn.close()


evidence_manager = EvidenceManager()


def register_file(case_number: str, device_uid: str, file_path: str | Path, sha256: Optional[str] = None, md5: Optional[str] = None, size: Optional[int] = None, acquired_time: Optional[str] = None) -> Dict[str, Any]:
    return evidence_manager.register_file(case_number, device_uid, file_path, sha256=sha256, md5=md5, size=size, acquired_time=acquired_time)


def register_directory(case_number: str, device_uid: str, directory_path: str | Path) -> List[Dict[str, Any]]:
    return evidence_manager.register_directory(case_number, device_uid, directory_path)


def get_evidence_by_case(case_number: str) -> List[Dict[str, Any]]:
    return evidence_manager.get_evidence_by_case(case_number)


def get_evidence_by_device(case_number: str, device_uid: str) -> List[Dict[str, Any]]:
    return evidence_manager.get_evidence_by_device(case_number, device_uid)


def get_evidence_count(case_number: Optional[str] = None, device_uid: Optional[str] = None) -> int:
    return evidence_manager.get_evidence_count(case_number=case_number, device_uid=device_uid)
