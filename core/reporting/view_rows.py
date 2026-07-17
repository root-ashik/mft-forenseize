"""Convert parsed investigation records into exportable row dicts."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.device.calls_loader import DeviceCall, duration_label
from core.device.contacts_loader import DeviceContact
from core.device.sms_loader import DeviceMessage
from core.reporting.tabular_export import ColumnDef

CALL_COLUMNS: List[ColumnDef] = [
    ("display_name", "Contact"),
    ("number", "Phone Number"),
    ("app", "App"),
    ("direction", "Direction"),
    ("call_type", "Type"),
    ("timestamp", "Date/Time"),
    ("duration", "Duration"),
    ("source", "Source"),
]

MESSAGE_COLUMNS: List[ColumnDef] = [
    ("address", "From / To"),
    ("message_type", "Type"),
    ("timestamp", "Date/Time"),
    ("thread_id", "Thread"),
    ("source", "Source"),
    ("body", "Message"),
]

CONTACT_COLUMNS: List[ColumnDef] = [
    ("display_name", "Name"),
    ("phone_number", "Phone"),
    ("email", "Email"),
    ("company", "Company"),
    ("call_count", "Calls"),
    ("source", "Source"),
]

BROWSER_COLUMNS: List[ColumnDef] = [
    ("artifact_type", "Type"),
    ("primary_text", "URL / Primary"),
    ("secondary_text", "Title / Secondary"),
    ("application", "Browser"),
    ("profile_name", "Profile"),
    ("event_time", "Date/Time"),
    ("evidence_id", "Evidence ID"),
]

TIMELINE_COLUMNS: List[ColumnDef] = [
    ("timeline_id", "Timeline ID"),
    ("event_timestamp_utc", "Timestamp (UTC)"),
    ("event_type", "Event Type"),
    ("title", "Title"),
    ("category", "Category"),
    ("collector_name", "Collector"),
    ("artifact_type", "Artifact Type"),
    ("severity", "Severity"),
    ("evidence_id", "Evidence ID"),
    ("evidence_reference", "Evidence Ref"),
    ("source_file", "Source File"),
    ("description", "Description"),
]

APPLICATION_COLUMNS: List[ColumnDef] = [
    ("display_name", "Application"),
    ("package_name", "Package"),
    ("functional_category", "Category"),
    ("install_category", "Install Type"),
    ("version", "Version"),
    ("hidden", "Hidden"),
    ("apk_acquired", "APK Acquired"),
]

RECOVERED_COLUMNS: List[ColumnDef] = [
    ("filename", "Filename"),
    ("file_type", "Type"),
    ("recovery_source", "Source"),
    ("size", "Size"),
    ("modified_time", "Modified"),
    ("source_path", "Original Path"),
    ("sha256", "SHA-256"),
    ("md5", "MD5"),
]


def _app_label(call: DeviceCall) -> str:
    if call.source == "device":
        return "Phone"
    return (call.app_key or "App").replace("_", " ").title()


def call_to_row(call: DeviceCall) -> Dict[str, Any]:
    return {
        "display_name": call.display_name or "—",
        "number": call.number or "—",
        "app": _app_label(call),
        "direction": call.direction.title() if call.direction else "—",
        "call_type": call.call_type.title() if call.call_type else "—",
        "timestamp": call.timestamp or "—",
        "duration": duration_label(call.duration_seconds),
        "source": call.source or "—",
    }


def calls_to_rows(calls: List[DeviceCall]) -> List[Dict[str, Any]]:
    return [call_to_row(call) for call in calls]


def message_to_row(message: DeviceMessage) -> Dict[str, Any]:
    return {
        "address": message.address or "—",
        "message_type": message.message_type or "—",
        "timestamp": message.timestamp or "—",
        "thread_id": message.thread_id or "—",
        "source": message.source or "—",
        "body": message.body or "",
    }


def messages_to_rows(messages: List[DeviceMessage]) -> List[Dict[str, Any]]:
    return [message_to_row(message) for message in messages]


def contact_to_row(contact: DeviceContact, *, call_count: int = 0) -> Dict[str, Any]:
    return {
        "display_name": contact.display_name or "—",
        "phone_number": contact.phone_number or "—",
        "email": contact.email or "—",
        "company": contact.company or "—",
        "call_count": call_count,
        "source": contact.source or "—",
    }


def contacts_to_rows(
    contacts: List[DeviceContact],
    *,
    calls_by_phone: Optional[Dict[str, List[DeviceCall]]] = None,
) -> List[Dict[str, Any]]:
    calls_by_phone = calls_by_phone or {}
    return [
        contact_to_row(contact, call_count=len(calls_by_phone.get(contact.phone_number, [])))
        for contact in contacts
    ]


def browser_to_row(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "artifact_type": row.get("artifact_type") or "—",
        "primary_text": row.get("primary_text") or "—",
        "secondary_text": row.get("secondary_text") or "—",
        "application": row.get("application") or row.get("app_key") or "—",
        "profile_name": row.get("profile_name") or "—",
        "event_time": row.get("event_time") or "—",
        "evidence_id": row.get("evidence_id") or "—",
    }


def browser_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [browser_to_row(row) for row in rows]


def timeline_to_row(event: Dict[str, Any]) -> Dict[str, Any]:
    return {key: event.get(key, "") for key, _header in TIMELINE_COLUMNS}


def application_to_row(display_row: Any) -> Dict[str, Any]:
    entry = display_row.entry
    return {
        "display_name": display_row.display_name or entry.package_name,
        "package_name": entry.package_name,
        "functional_category": display_row.functional_category,
        "install_category": entry.category,
        "version": entry.version_name or "—",
        "hidden": bool(entry.hidden),
        "apk_acquired": bool(entry.apk_acquired),
    }


def applications_to_rows(rows: List[Any]) -> List[Dict[str, Any]]:
    return [application_to_row(row) for row in rows]


def recovered_to_row(record: Dict[str, Any]) -> Dict[str, Any]:
    from pathlib import Path

    from core.recovery.recovery_engine import source_label

    path = record.get("path") or record.get("destination_path") or ""
    return {
        "filename": record.get("filename") or Path(str(path)).name,
        "file_type": (record.get("_recovery_kind") or record.get("artifact_type") or "other").title(),
        "recovery_source": record.get("_recovery_source_label") or source_label(record.get("_recovery_source", "other")),
        "size": record.get("size") or 0,
        "modified_time": record.get("modified_time") or "—",
        "source_path": record.get("source_path") or "—",
        "sha256": record.get("sha256") or "—",
        "md5": record.get("md5") or "—",
    }


def recovered_rows(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [recovered_to_row(record) for record in records]
