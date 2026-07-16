"""Load device contacts from acquired evidence."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set

from core.device.adb_content_parser import load_json_list, parse_content_query_rows


@dataclass
class DeviceContact:
    contact_id: str
    display_name: str
    phone_number: str
    source: str = "device"
    email: str = ""
    company: str = ""
    sources: Set[str] = field(default_factory=set)

    def search_text(self) -> str:
        return f"{self.display_name} {self.phone_number} {self.email} {self.company} {self.contact_id}".lower()


def normalize_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) > 10:
        return digits[-10:]
    return digits


def _valid_phone(value: str) -> bool:
    digits = normalize_phone(value)
    return len(digits) >= 7


def _normalize_contact_row(row: Dict[str, str], source: str) -> Optional[DeviceContact]:
    mimetype = (row.get("mimetype") or "").lower()
    number = (
        row.get("data1")
        or row.get("data4")
        or row.get("number")
        or row.get("phone")
        or row.get("address")
        or ""
    ).strip()
    if mimetype and "phone" not in mimetype and not _valid_phone(number):
        return None
    if not _valid_phone(number):
        return None

    name = (
        row.get("display_name")
        or row.get("name")
        or row.get("contact_display_name")
        or row.get("sort_key")
        or ""
    ).strip()
    contact_id = (
        row.get("contact_id")
        or row.get("_id")
        or row.get("raw_contact_id")
        or normalize_phone(number)
        or name
    ).strip()
    email = (row.get("email") or row.get("data1") if "email" in mimetype else "") or ""
    company = (row.get("company") or row.get("organization") or "").strip()

    return DeviceContact(
        contact_id=contact_id or "unknown",
        display_name=name or number,
        phone_number=number,
        source=source,
        email=email.strip(),
        company=company,
        sources={source},
    )


def _from_connector_json(path: Path) -> List[DeviceContact]:
    contacts: List[DeviceContact] = []
    for row in load_json_list(path, "contacts"):
        phones = row.get("phones") or []
        if phones:
            for phone in phones:
                number = str(phone.get("number") or "").strip()
                if not _valid_phone(number):
                    continue
                contacts.append(
                    DeviceContact(
                        contact_id=str(row.get("contact_id", "")),
                        display_name=str(row.get("display_name") or number),
                        phone_number=number,
                        source="connector",
                        sources={"connector"},
                    )
                )
    return contacts


def _dedupe_contacts(contacts: List[DeviceContact]) -> List[DeviceContact]:
    merged: Dict[str, DeviceContact] = {}
    for item in contacts:
        phone_key = normalize_phone(item.phone_number)
        if not phone_key:
            continue
        existing = merged.get(phone_key)
        if existing is None:
            merged[phone_key] = item
            continue
        existing.sources.update(item.sources)
        if len(item.display_name) > len(existing.display_name):
            existing.display_name = item.display_name
        if not existing.email and item.email:
            existing.email = item.email
        if not existing.company and item.company:
            existing.company = item.company
        if existing.contact_id in {"", "unknown"} and item.contact_id not in {"", "unknown"}:
            existing.contact_id = item.contact_id
        existing.source = ", ".join(sorted(existing.sources))
    return sorted(merged.values(), key=lambda item: item.display_name.lower())


def load_device_contacts(evidence_root: Path) -> List[DeviceContact]:
    """Load deduplicated contacts from acquisition evidence."""
    contacts: List[DeviceContact] = []

    json_path = evidence_root / "contacts" / "contacts.json"
    if json_path.exists():
        for row in load_json_list(json_path, "contacts"):
            item = _normalize_contact_row({k: str(v) for k, v in row.items()}, "device")
            if item:
                contacts.append(item)
    else:
        txt_path = evidence_root / "contacts" / "contacts.txt"
        if txt_path.exists():
            for row in parse_content_query_rows(txt_path.read_text(encoding="utf-8", errors="replace")):
                item = _normalize_contact_row(row, "device")
                if item:
                    contacts.append(item)
        phones_path = evidence_root / "contacts" / "contacts_phones.txt"
        if phones_path.exists():
            for row in parse_content_query_rows(phones_path.read_text(encoding="utf-8", errors="replace")):
                item = _normalize_contact_row(row, "device")
                if item:
                    contacts.append(item)

    connector_root = evidence_root / "connector_exports"
    if connector_root.exists():
        for json_file in connector_root.rglob("contacts.json"):
            contacts.extend(_from_connector_json(json_file))

    return _dedupe_contacts(contacts)
