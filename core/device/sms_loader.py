"""Load device SMS messages from acquired evidence."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from core.device.adb_content_parser import load_json_list, parse_content_query_rows

_SMS_TYPE_LABELS = {
    "1": "Inbox",
    "2": "Sent",
    "3": "Draft",
    "4": "Outbox",
    "5": "Failed",
    "6": "Queued",
}


@dataclass
class DeviceMessage:
    message_id: str
    address: str
    body: str
    timestamp: str
    message_type: str
    thread_id: str = ""
    source: str = "device"

    def search_text(self) -> str:
        return f"{self.address} {self.body} {self.message_type}".lower()


def _format_timestamp(raw: str) -> str:
    if not raw:
        return "—"
    try:
        millis = int(raw)
        if millis > 1_000_000_000_000:
            millis //= 1000
        elif millis < 1_000_000_000:
            millis *= 1000
        return datetime.fromtimestamp(millis / 1000).strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return raw


def _normalize_sms_row(row: Dict[str, str], source: str) -> Optional[DeviceMessage]:
    body = (row.get("body") or row.get("message") or "").strip()
    address = (row.get("address") or row.get("phone") or row.get("number") or "Unknown").strip()
    message_id = (row.get("_id") or row.get("id") or f"{address}:{row.get('date', '')}").strip()
    if not body and not address:
        return None
    msg_type = row.get("type") or row.get("message_type") or ""
    type_label = _SMS_TYPE_LABELS.get(str(msg_type), str(msg_type) if msg_type else "SMS")
    return DeviceMessage(
        message_id=message_id,
        address=address,
        body=body or "—",
        timestamp=_format_timestamp(row.get("date") or row.get("timestamp") or ""),
        message_type=type_label,
        thread_id=str(row.get("thread_id") or ""),
        source=source,
    )


def _from_connector_json(path: Path) -> List[DeviceMessage]:
    messages: List[DeviceMessage] = []
    for row in load_json_list(path, "messages"):
        messages.append(
            DeviceMessage(
                message_id=str(row.get("id", "")),
                address=str(row.get("address") or "Unknown"),
                body=str(row.get("body") or "—"),
                timestamp=_format_timestamp(str(row.get("date", ""))),
                message_type=_SMS_TYPE_LABELS.get(str(row.get("type", "")), "SMS"),
                thread_id="",
                source="connector",
            )
        )
    return messages


def load_device_messages(evidence_root: Path) -> List[DeviceMessage]:
    """Load SMS/MMS messages from acquisition evidence."""
    messages: List[DeviceMessage] = []
    seen: set[str] = set()

    def _add(item: DeviceMessage) -> None:
        key = f"{item.message_id}|{item.timestamp}|{item.body}"
        if key in seen:
            return
        seen.add(key)
        messages.append(item)

    json_path = evidence_root / "sms" / "messages.json"
    if json_path.exists():
        for row in load_json_list(json_path, "messages"):
            item = _normalize_sms_row({k: str(v) for k, v in row.items()}, "device")
            if item:
                _add(item)

    sms_dir = evidence_root / "sms"
    for filename in ("sms_all.txt", "sms_inbox.txt", "sms_sent.txt"):
        path = sms_dir / filename
        if not path.exists():
            continue
        for row in parse_content_query_rows(path.read_text(encoding="utf-8", errors="replace")):
            item = _normalize_sms_row(row, "device")
            if item:
                _add(item)

    connector_root = evidence_root / "connector_exports"
    if connector_root.exists():
        for json_file in connector_root.rglob("sms.json"):
            for item in _from_connector_json(json_file):
                _add(item)

    return sorted(messages, key=lambda item: item.timestamp, reverse=True)
