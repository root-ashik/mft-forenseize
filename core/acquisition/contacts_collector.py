"""Collects device contacts and SMS/MMS from the Android content providers."""

from __future__ import annotations

import json
from typing import Any, Dict, List

from core.acquisition.base import BaseCollector
from core.device.adb_content_parser import parse_content_query_rows


class ContactsCollector(BaseCollector):
    """Queries contacts and SMS via ``adb shell content query``."""

    name = "contacts"
    label = "Contacts"

    _CONTACT_URIS = (
        ("content://com.android.contacts/contacts", "contacts_provider.txt"),
        ("content://com.android.contacts/data/phones", "contacts_phones.txt"),
        ("content://contacts/phones/", "contacts.txt"),
    )

    _SMS_URIS = (
        ("content://sms/", "sms_all.txt"),
        ("content://sms/inbox", "sms_inbox.txt"),
        ("content://sms/sent", "sms_sent.txt"),
    )

    _CALL_LOG_URIS = (
        ("content://call_log/calls", "call_log_calls.txt"),
        ("content://com.android.contacts/calls", "call_log_contacts_provider.txt"),
    )

    def collect(self) -> Dict[str, Any]:
        contacts_dir = self._ensure_dir(self.ctx.evidence_root / "contacts")
        sms_dir = self._ensure_dir(self.ctx.evidence_root / "sms")
        call_logs_dir = self._ensure_dir(self.ctx.evidence_root / "call_logs")
        errors: List[str] = []

        try:
            self.ctx.diagnostic("INFO", "Contacts: query START")
            all_contact_rows: List[Dict[str, str]] = []
            for uri, filename in self._CONTACT_URIS:
                try:
                    output = self.ctx.run_adb(["shell", "content", "query", "--uri", uri])
                    text = output or ""
                    self._write_text(contacts_dir / filename, text, "Contacts", "contacts", uri)
                    all_contact_rows.extend(parse_content_query_rows(text))
                except Exception as exc:
                    errors.append(f"contacts {uri}: {exc}")

            contacts_json = contacts_dir / "contacts.json"
            contacts_json.write_text(
                json.dumps({"contacts": all_contact_rows, "count": len(all_contact_rows)}, indent=2),
                encoding="utf-8",
            )
            self._append_evidence_index_entry(
                contacts_json, "Contacts", "contacts", "contacts.json", source_path="content://contacts"
            )

            all_sms_rows: List[Dict[str, str]] = []
            for uri, filename in self._SMS_URIS:
                try:
                    output = self.ctx.run_adb(["shell", "content", "query", "--uri", uri])
                    text = output or ""
                    self._write_text(sms_dir / filename, text, "SMS", "sms", uri)
                    all_sms_rows.extend(parse_content_query_rows(text))
                except Exception as exc:
                    errors.append(f"sms {uri}: {exc}")

            messages_json = sms_dir / "messages.json"
            messages_json.write_text(
                json.dumps({"messages": all_sms_rows, "count": len(all_sms_rows)}, indent=2),
                encoding="utf-8",
            )
            self._append_evidence_index_entry(
                messages_json, "SMS", "sms", "messages.json", source_path="content://sms"
            )

            all_call_rows: List[Dict[str, str]] = []
            for uri, filename in self._CALL_LOG_URIS:
                try:
                    output = self.ctx.run_adb(["shell", "content", "query", "--uri", uri])
                    text = output or ""
                    self._write_text(call_logs_dir / filename, text, "Call Logs", "call_logs", uri)
                    all_call_rows.extend(parse_content_query_rows(text))
                except Exception as exc:
                    errors.append(f"call_logs {uri}: {exc}")

            call_logs_json = call_logs_dir / "call_logs.json"
            call_payload: Dict[str, Any] = {
                "calls": all_call_rows,
                "count": len(all_call_rows),
                "source": "adb_content_query",
            }
            if not all_call_rows:
                call_payload["warning"] = (
                    "No call log rows from ADB. Grant Call logs permission in the MFT-Pro Connector app "
                    "on the phone — direct ADB queries are blocked on Android 10+ without root."
                )
            call_logs_json.write_text(json.dumps(call_payload, indent=2), encoding="utf-8")
            self._append_evidence_index_entry(
                call_logs_json, "Call Logs", "call_logs", "call_logs.json", source_path="content://call_log/calls"
            )

            status = "success" if all_contact_rows or all_sms_rows or all_call_rows else "partial"
            self.ctx.write_log("extract_contacts", status)
            self.ctx.log(
                "SUCCESS" if status == "success" else "INFO",
                f"Contacts: {len(all_contact_rows)} contact row(s), {len(all_sms_rows)} message row(s), "
                f"{len(all_call_rows)} call log row(s)",
            )
            return {
                "status": status,
                "path": str(contacts_dir),
                "contacts_count": len(all_contact_rows),
                "messages_count": len(all_sms_rows),
                "call_logs_count": len(all_call_rows),
                "errors": errors,
                "logs": [self.ctx.log("INFO", "Extracting contacts, SMS, and call logs")],
            }
        except Exception as exc:
            self.ctx.log("ERROR", f"Contacts/SMS extraction failed: {exc}")
            return {
                "status": "error",
                "path": str(contacts_dir),
                "error": str(exc),
                "errors": errors,
                "logs": [self.ctx.log("ERROR", f"Contacts/SMS extraction failed: {exc}")],
            }
