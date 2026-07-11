"""Collects device identity/status information and registers the device."""

from __future__ import annotations

from typing import Any, Dict

from core.acquisition.base import BaseCollector
from database.case_manager import add_custody_event, create_device_record, load_case


class DeviceCollector(BaseCollector):
    """Queries the device (via adb) for identity/status and persists it."""

    name = "device_information"
    label = "Device Info"

    def _register_device(self, info: Dict[str, Any]) -> None:
        case_data = load_case(self.ctx.case_number)
        if case_data:
            create_device_record(
                self.ctx.case_number,
                self.ctx.device_id,
                {
                    "model": info.get("model", ""),
                    "manufacturer": info.get("manufacturer", ""),
                    "android_version": info.get("android_version", ""),
                    "serial": info.get("serial", ""),
                    "status": "acquired",
                },
            )
            add_custody_event(case_data["case_id"], "Device Added", f"Device registered: {self.ctx.device_id}")

    def _create_metadata(self, info: Dict[str, Any]) -> None:
        self._write_json(self.ctx.device_root / "metadata.json", info)

    def collect(self) -> Dict[str, Any]:
        output_path = self._ensure_dir(self.ctx.evidence_root / "device_information") / "device_info.json"
        try:
            self.ctx.diagnostic("INFO", "Device Info: get_device_info START")
            if hasattr(self.ctx.adb_manager, "get_device_info"):
                info = self.ctx.adb_manager.get_device_info()
            else:
                info = {
                    "model": "Unknown",
                    "manufacturer": "Unknown",
                    "android_version": "Unknown",
                    "serial": "Unknown",
                    "battery": "Unknown",
                    "storage": "Unknown",
                }
            self.ctx.diagnostic("INFO", "Device Info: get_device_info END")

            self.ctx.diagnostic("INFO", f"Device Info: write_json START -> {output_path}")
            self._write_json(output_path, info)
            self._create_metadata(info)
            self._register_device(info)
            self._append_evidence_index_entry(output_path, "Device Information", "device_information", "device_info")
            self.ctx.diagnostic("INFO", f"Device Info: write_json/register END -> {output_path}")
            self.ctx.write_log("extract_device_information", "success")
            self.ctx.log("SUCCESS", f"Device information saved to {output_path}")
            return {
                "status": "success",
                "path": str(output_path),
                "data": info,
                "logs": [self.ctx.log("INFO", "Extracting device information")],
            }
        except Exception as exc:
            self.ctx.log("ERROR", f"Device information extraction failed: {exc}")
            return {
                "status": "error",
                "path": str(output_path),
                "error": str(exc),
                "logs": [self.ctx.log("ERROR", f"Device information extraction failed: {exc}")],
            }
