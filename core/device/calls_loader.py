"""Load device call logs and link them to contacts."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from core.device.adb_content_parser import load_json_list, parse_content_query_rows
from core.device.contacts_loader import DeviceContact
from core.device.timestamp_utils import format_epoch_timestamp
from database.mft_database import MFTDatabase, get_db

_CALL_TYPE_LABELS = {
    1: "incoming",
    2: "outgoing",
    3: "missed",
    4: "voicemail",
    5: "rejected",
    6: "blocked",
}


@dataclass
class DeviceCall:
    number: str
    display_name: str
    direction: str
    call_type: str
    timestamp: str
    duration_seconds: Optional[int]
    source: str
    app_key: str = ""

    def search_text(self) -> str:
        return f"{self.display_name} {self.number} {self.direction} {self.call_type} {self.source} {self.app_key}".lower()


def normalize_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) > 10:
        return digits[-10:]
    return digits


def phones_match(left: str, right: str) -> bool:
    a = normalize_phone(left)
    b = normalize_phone(right)
    if not a or not b or len(a) < 7 or len(b) < 7:
        return False
    return a == b


def _format_timestamp(value: object) -> str:
    return format_epoch_timestamp(value, utc=True)


def _safe_int(value: object) -> Optional[int]:
    if value in (None, "", "NULL", "null"):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _direction_label(value: object) -> str:
    if isinstance(value, int):
        return _CALL_TYPE_LABELS.get(value, "unknown")
    text = str(value or "").strip()
    if text.isdigit():
        return _CALL_TYPE_LABELS.get(int(text), "unknown")
    lowered = text.lower()
    if lowered in set(_CALL_TYPE_LABELS.values()):
        return lowered
    return lowered or "unknown"


def duration_label(seconds: Optional[int]) -> str:
    if seconds is None:
        return "—"
    seconds = max(0, int(seconds))
    minutes, secs = divmod(seconds, 60)
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def _from_connector_calls(path: Path) -> List[DeviceCall]:
    calls: List[DeviceCall] = []
    for row in load_json_list(path, "calls"):
        number = str(row.get("number") or "").strip()
        if not number:
            continue
        calls.append(
            DeviceCall(
                number=number,
                display_name=str(row.get("name") or row.get("cached_name") or "—"),
                direction=_direction_label(row.get("type")),
                call_type="phone",
                timestamp=_format_timestamp(row.get("date")),
                duration_seconds=_safe_int(row.get("duration")),
                source="device",
            )
        )
    return calls


def _from_content_rows(rows: List[Dict[str, str]]) -> List[DeviceCall]:
    calls: List[DeviceCall] = []
    for row in rows:
        number = (row.get("number") or row.get("address") or "").strip()
        if not number:
            continue
        duration_raw = row.get("duration")
        duration = _safe_int(duration_raw) if duration_raw is not None else None
        if duration is None and duration_raw and str(duration_raw).isdigit():
            duration = int(duration_raw)
        calls.append(
            DeviceCall(
                number=number,
                display_name=(row.get("name") or row.get("cached_name") or "—").strip(),
                direction=_direction_label(row.get("type")),
                call_type="phone",
                timestamp=_format_timestamp(row.get("date")),
                duration_seconds=duration,
                source="device",
            )
        )
    return calls


def _load_device_call_logs(evidence_root: Path) -> List[DeviceCall]:
    calls: List[DeviceCall] = []
    call_dir = evidence_root / "call_logs"
    if call_dir.exists():
        for txt_file in sorted(call_dir.glob("*.txt")):
            calls.extend(_from_content_rows(parse_content_query_rows(txt_file.read_text(encoding="utf-8", errors="replace"))))
        for json_file in sorted(call_dir.glob("*.json")):
            calls.extend(_from_connector_calls(json_file))

    connector_root = evidence_root / "connector_exports"
    if connector_root.exists():
        for json_file in connector_root.rglob("call_logs.json"):
            calls.extend(_from_connector_calls(json_file))
    return _dedupe_phone_calls(calls)


def _dedupe_phone_calls(calls: List[DeviceCall]) -> List[DeviceCall]:
    seen: set[str] = set()
    unique: List[DeviceCall] = []
    for call in calls:
        key = f"{call.timestamp}|{call.number}|{call.direction}|{call.duration_seconds}"
        if key in seen:
            continue
        seen.add(key)
        unique.append(call)
    return unique


def _load_app_calls(
    case_number: str,
    device_uid: Optional[str],
    evidence_root: Path,
    db_path: Optional[str] = None,
) -> List[DeviceCall]:
    from core.messaging.contact_resolver import ContactResolver

    resolver = ContactResolver(
        case_number=case_number,
        device_uid=device_uid,
        evidence_root=evidence_root,
        db_path=db_path,
    )
    resolver.load()
    db = MFTDatabase(db_path) if db_path else get_db()
    conn = db._connect()
    calls: List[DeviceCall] = []
    try:
        query = """
            SELECT mc.call_type,
                   mc.call_direction,
                   mc.started_time,
                   mc.duration_seconds,
                   c.app_key,
                   p.display_name,
                   p.phone,
                   p.profile_identifier
            FROM message_calls mc
            JOIN conversations c ON c.conversation_id = mc.conversation_id
            LEFT JOIN participants p ON p.participant_id = mc.participant_id
            WHERE c.case_number = ?
        """
        params: List[object] = [case_number]
        if device_uid:
            query += " AND c.device_uid = ?"
            params.append(device_uid)
        query += " ORDER BY mc.started_time DESC"
        rows = conn.execute(query, params).fetchall()
        for row in rows:
            payload = dict(row)
            identifier = str(payload.get("phone") or payload.get("profile_identifier") or "").strip()
            if not identifier or identifier.lower() == "self":
                continue
            resolved_phone = resolver._phone_for_identifier(identifier) or identifier
            display_name = resolver.resolve_identifier_name(identifier) or str(payload.get("display_name") or resolved_phone)
            calls.append(
                DeviceCall(
                    number=resolved_phone,
                    display_name=display_name,
                    direction=str(payload.get("call_direction") or "unknown"),
                    call_type=str(payload.get("call_type") or "voice"),
                    timestamp=str(payload.get("started_time") or "—"),
                    duration_seconds=payload.get("duration_seconds"),
                    source="app",
                    app_key=str(payload.get("app_key") or ""),
                )
            )
    finally:
        conn.close()
    return calls


def load_phone_call_logs(evidence_root: Path) -> List[DeviceCall]:
    """Load native device call history (cellular SIM / dialer)."""
    return _load_device_call_logs(evidence_root)


def load_messaging_app_calls(
    evidence_root: Path,
    *,
    case_number: str,
    device_uid: Optional[str] = None,
    db_path: Optional[str] = None,
) -> List[DeviceCall]:
    """Load VoIP calls parsed from messaging apps (WhatsApp, Telegram, etc.)."""
    return _load_app_calls(case_number, device_uid, evidence_root, db_path=db_path)


def load_calls_for_app(
    evidence_root: Path,
    *,
    case_number: str,
    device_uid: Optional[str] = None,
    app_key: str,
    db_path: Optional[str] = None,
) -> List[DeviceCall]:
    """Load call logs for one source (phone, whatsapp, telegram, …)."""
    if app_key in {"phone", "device"}:
        return load_phone_call_logs(evidence_root)
    if app_key == "all":
        return load_contact_calls(
            evidence_root,
            case_number=case_number,
            device_uid=device_uid,
            db_path=db_path,
        )
    calls = load_messaging_app_calls(
        evidence_root,
        case_number=case_number,
        device_uid=device_uid,
        db_path=db_path,
    )
    return [call for call in calls if call.app_key == app_key]


def load_contact_calls(
    evidence_root: Path,
    *,
    case_number: Optional[str] = None,
    device_uid: Optional[str] = None,
    db_path: Optional[str] = None,
) -> List[DeviceCall]:
    """Load device and messaging-app calls for contact correlation."""
    calls = load_phone_call_logs(evidence_root)
    if case_number:
        calls.extend(load_messaging_app_calls(
            evidence_root,
            case_number=case_number,
            device_uid=device_uid,
            db_path=db_path,
        ))
    return calls


def calls_for_contact(contact: DeviceContact | str, calls: List[DeviceCall]) -> List[DeviceCall]:
    if isinstance(contact, str):
        phone = contact
        name = ""
    else:
        phone = contact.phone_number
        name = contact.display_name.strip().lower()

    matched: List[DeviceCall] = []
    seen: set[str] = set()
    for call in calls:
        key = f"{call.timestamp}|{call.number}|{call.direction}|{call.app_key}"
        if key in seen:
            continue
        if phones_match(phone, call.number):
            seen.add(key)
            matched.append(call)
            continue
        call_name = call.display_name.strip().lower()
        if name and call_name and (name == call_name or name in call_name or call_name in name):
            seen.add(key)
            matched.append(call)
    return matched


def summarize_calls(calls: List[DeviceCall]) -> Dict[str, int]:
    summary = {
        "total": len(calls),
        "incoming": 0,
        "outgoing": 0,
        "missed": 0,
        "rejected": 0,
        "app_calls": 0,
    }
    for call in calls:
        direction = call.direction.lower()
        if direction == "incoming":
            summary["incoming"] += 1
        elif direction == "outgoing":
            summary["outgoing"] += 1
        elif direction == "missed":
            summary["missed"] += 1
        elif direction == "rejected":
            summary["rejected"] += 1
        if call.source == "app":
            summary["app_calls"] += 1
    return summary
