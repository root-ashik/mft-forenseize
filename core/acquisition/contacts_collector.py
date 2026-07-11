"""Collects the device contacts list."""

from __future__ import annotations

from typing import Any, Dict

from core.acquisition.base import BaseCollector


class ContactsCollector(BaseCollector):
    """Queries the contacts content provider via adb."""

    name = "contacts"
    label = "Contacts"

    def collect(self) -> Dict[str, Any]:
        output_path = self._ensure_dir(self.ctx.evidence_root / "contacts") / "contacts.txt"
        try:
            self.ctx.diagnostic("INFO", "Contacts: query START")
            contacts = self.ctx.run_adb(["shell", "content", "query", "--uri", "content://contacts/phones/"])
            self._write_text(output_path, contacts or "", "Contacts", "contacts", "content://contacts/phones/")
            self.ctx.write_log("extract_contacts", "success")
            self.ctx.log("SUCCESS", f"Contacts saved to {output_path}")
            return {"status": "success", "path": str(output_path), "logs": [self.ctx.log("INFO", "Extracting contacts")]}
        except Exception as exc:
            self.ctx.log("ERROR", f"Contacts extraction failed: {exc}")
            return {
                "status": "error",
                "path": str(output_path),
                "error": str(exc),
                "logs": [self.ctx.log("ERROR", f"Contacts extraction failed: {exc}")],
            }
