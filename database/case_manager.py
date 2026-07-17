import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from core.hashing.case_integrity import compute_case_integrity, merge_integrity_into_case_json, read_integrity_from_case_json
from database.mft_database import get_db


class CaseManager:
    def __init__(self, cases_root: Optional[str] = None):
        self.cases_root = Path(cases_root) if cases_root else Path(__file__).resolve().parent.parent / "cases"
        self.cases_root.mkdir(parents=True, exist_ok=True)
        self.db = get_db()

    def _case_dir(self, case_number: str) -> Path:
        return self.cases_root / case_number

    def _case_file(self, case_number: str) -> Path:
        return self._case_dir(case_number) / "case.json"

    def read_case_json(self, case_number: str) -> Dict[str, str]:
        case_file = self._case_file(case_number)
        if not case_file.exists():
            return {}
        try:
            payload = json.loads(case_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return payload if isinstance(payload, dict) else {}

    def get_case_integrity(self, case_number: str) -> Dict[str, str]:
        return read_integrity_from_case_json(self._case_file(case_number))

    def refresh_case_integrity(
        self,
        case_number: str,
        *,
        device_uid: Optional[str] = None,
    ) -> Dict[str, str]:
        """Recompute and persist aggregate case MD5/SHA-1 from the evidence inventory."""
        integrity = compute_case_integrity(case_number, device_uid=device_uid)
        payload = merge_integrity_into_case_json(self._case_file(case_number), integrity)
        case_row = self.load_case(case_number)
        if case_row:
            self.add_custody_event(
                case_id=int(case_row["case_id"]),
                event_type="Case Integrity Updated",
                event_message=(
                    f"Case MD5={integrity.get('case_md5')} SHA-1={integrity.get('case_sha1')} "
                    f"({integrity.get('evidence_count', 0)} evidence file(s))"
                ),
            )
        return dict(payload.get("integrity") or integrity)

    def create_case(self, case_data: Dict[str, str]) -> Dict[str, str]:
        case_number = (case_data.get("case_number") or "").strip()
        if not case_number:
            raise ValueError("Case number is required")

        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        normalized_case = {
            "case_name": case_data.get("case_name", "").strip(),
            "case_number": case_number,
            "examiner_name": case_data.get("examiner_name", "").strip(),
            "organization": case_data.get("organization", "").strip(),
            "description": case_data.get("description", "").strip(),
            "created_at": created_at,
            "updated_at": created_at,
        }

        case_dir = self._case_dir(case_number)
        if case_dir.exists():
            raise FileExistsError(f"Case '{case_number}' already exists")

        case_dir.mkdir(parents=True, exist_ok=True)
        (case_dir / "devices").mkdir(parents=True, exist_ok=True)
        (case_dir / "reports").mkdir(parents=True, exist_ok=True)
        (case_dir / "exports").mkdir(parents=True, exist_ok=True)
        (case_dir / "logs").mkdir(parents=True, exist_ok=True)

        with self.db._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO cases (case_number, case_name, examiner_name, organization, description, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    normalized_case["case_number"],
                    normalized_case["case_name"],
                    normalized_case["examiner_name"],
                    normalized_case["organization"],
                    normalized_case["description"],
                    normalized_case["created_at"],
                    normalized_case["updated_at"],
                ),
            )
            case_id = cursor.lastrowid
            normalized_case["case_id"] = case_id

        self.add_custody_event(case_id=case_id, event_type="Case Created", event_message=f"Case created: {case_number}")

        case_file = case_dir / "case.json"
        with case_file.open("w", encoding="utf-8") as handle:
            json.dump(normalized_case, handle, indent=2)

        return normalized_case

    def load_case(self, case_number: str) -> Optional[Dict[str, str]]:
        with self.db._connect() as conn:
            row = conn.execute(
                "SELECT * FROM cases WHERE case_number = ?",
                (case_number,),
            ).fetchone()

        if row is None:
            return None

        return {
            "case_id": row["case_id"],
            "case_number": row["case_number"],
            "case_name": row["case_name"],
            "examiner_name": row["examiner_name"],
            "organization": row["organization"],
            "description": row["description"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def get_device_record(self, case_number: str, device_uid: str) -> Optional[Dict[str, str]]:
        case_row = self.load_case(case_number)
        if not case_row:
            return None

        with self.db._connect() as conn:
            row = conn.execute(
                "SELECT * FROM devices WHERE case_id = ? AND device_uid = ?",
                (case_row["case_id"], device_uid),
            ).fetchone()

        if row is None:
            return None

        return {
            "case_id": row["case_id"],
            "device_id": row["device_id"],
            "device_uid": row["device_uid"],
            "model": row["model"],
            "manufacturer": row["manufacturer"],
            "android_version": row["android_version"],
            "serial": row["serial"],
            "status": row["status"],
            "created_at": row["created_at"],
        }

    def save_case(self, case_data: Dict[str, str]) -> Dict[str, str]:
        case_number = (case_data.get("case_number") or "").strip()
        if not case_number:
            raise ValueError("Case number is required")

        case_data = dict(case_data)
        case_data["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        with self.db._connect() as conn:
            conn.execute(
                """
                UPDATE cases
                SET case_name = ?, examiner_name = ?, organization = ?, description = ?, updated_at = ?
                WHERE case_number = ?
                """,
                (
                    case_data.get("case_name", ""),
                    case_data.get("examiner_name", ""),
                    case_data.get("organization", ""),
                    case_data.get("description", ""),
                    case_data["updated_at"],
                    case_number,
                ),
            )

        case_dir = self._case_dir(case_number)
        case_dir.mkdir(parents=True, exist_ok=True)
        case_file = case_dir / "case.json"
        with case_file.open("w", encoding="utf-8") as handle:
            json.dump(case_data, handle, indent=2)

        return case_data

    def list_cases(self) -> List[Dict[str, str]]:
        with self.db._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM cases ORDER BY created_at DESC"
            ).fetchall()

        return [
            {
                "case_id": row["case_id"],
                "case_number": row["case_number"],
                "case_name": row["case_name"],
                "examiner_name": row["examiner_name"],
                "organization": row["organization"],
                "description": row["description"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]

    def create_device_record(self, case_number: str, device_uid: str, metadata: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        case_row = self.load_case(case_number)
        if not case_row:
            raise ValueError(f"Case '{case_number}' does not exist")

        existing_record = self.get_device_record(case_number, device_uid)
        if existing_record:
            return existing_record

        case_id = case_row["case_id"]
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        metadata = metadata or {}

        try:
            with self.db._connect() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO devices (case_id, device_uid, model, manufacturer, android_version, serial, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        case_id,
                        device_uid,
                        metadata.get("model", ""),
                        metadata.get("manufacturer", ""),
                        metadata.get("android_version", ""),
                        metadata.get("serial", ""),
                        metadata.get("status", "added"),
                        created_at,
                    ),
                )
                device_id = cursor.lastrowid
        except sqlite3.IntegrityError:
            existing_record = self.get_device_record(case_number, device_uid)
            if existing_record:
                return existing_record
            raise

        self.add_custody_event(case_id=case_id, device_id=device_id, event_type="Device Added", event_message=f"Device added: {device_uid}")

        return {
            "case_id": case_id,
            "device_id": device_id,
            "device_uid": device_uid,
            "model": metadata.get("model", ""),
            "manufacturer": metadata.get("manufacturer", ""),
            "android_version": metadata.get("android_version", ""),
            "serial": metadata.get("serial", ""),
            "status": metadata.get("status", "added"),
            "created_at": created_at,
        }

    def add_custody_event(self, case_id: int, event_type: str, event_message: str, device_id: Optional[int] = None) -> Dict[str, str]:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self.db._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO custody_events (case_id, device_id, event_type, event_message, timestamp)
                VALUES (?, ?, ?, ?, ?)
                """,
                (case_id, device_id, event_type, event_message, timestamp),
            )
            event_id = cursor.lastrowid

        return {
            "event_id": event_id,
            "case_id": case_id,
            "device_id": device_id,
            "event_type": event_type,
            "event_message": event_message,
            "timestamp": timestamp,
        }

    def get_custody_events(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, str]]:
        """Return the ordered chain-of-custody event history for a case (optionally scoped to one device)."""
        case_row = self.load_case(case_number)
        if not case_row:
            return []

        with self.db._connect() as conn:
            if device_uid:
                device_row = conn.execute(
                    "SELECT device_id FROM devices WHERE case_id = ? AND device_uid = ?",
                    (case_row["case_id"], device_uid),
                ).fetchone()
                if device_row is None:
                    rows = []
                else:
                    rows = conn.execute(
                        "SELECT * FROM custody_events WHERE case_id = ? AND (device_id IS NULL OR device_id = ?) ORDER BY timestamp ASC",
                        (case_row["case_id"], device_row["device_id"]),
                    ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM custody_events WHERE case_id = ? ORDER BY timestamp ASC",
                    (case_row["case_id"],),
                ).fetchall()

        return [
            {
                "event_id": row["event_id"],
                "case_id": row["case_id"],
                "device_id": row["device_id"],
                "event_type": row["event_type"],
                "event_message": row["event_message"],
                "timestamp": row["timestamp"],
            }
            for row in rows
        ]


case_manager = CaseManager()


def create_case(case_data: Dict[str, str]) -> Dict[str, str]:
    return case_manager.create_case(case_data)


def load_case(case_number: str) -> Optional[Dict[str, str]]:
    return case_manager.load_case(case_number)


def save_case(case_data: Dict[str, str]) -> Dict[str, str]:
    return case_manager.save_case(case_data)


def list_cases() -> List[Dict[str, str]]:
    return case_manager.list_cases()


def get_device_record(case_number: str, device_uid: str) -> Optional[Dict[str, str]]:
    return case_manager.get_device_record(case_number, device_uid)


def create_device_record(case_number: str, device_uid: str, metadata: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    return case_manager.create_device_record(case_number, device_uid, metadata)


def add_custody_event(case_id: int, event_type: str, event_message: str, device_id: Optional[int] = None) -> Dict[str, str]:
    return case_manager.add_custody_event(case_id, event_type, event_message, device_id)


def get_custody_events(case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, str]]:
    return case_manager.get_custody_events(case_number, device_uid)
