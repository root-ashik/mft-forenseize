"""Builds a flat CSV inventory of every locally acquired file."""

from __future__ import annotations

import csv
from typing import Any, Dict, List

from core.acquisition.base import BaseCollector


class InventoryCollector(BaseCollector):
    """Scans the local device folder and writes ``file_inventory.csv``."""

    name = "file_system_inventory"
    label = "Inventory"

    def collect(self) -> Dict[str, Any]:
        inventory_path = self._ensure_dir(self.ctx.evidence_root / "logs") / "file_inventory.csv"
        try:
            rows: List[Dict[str, Any]] = []
            self.ctx.diagnostic("INFO", f"Inventory: local scan START -> {self.ctx.device_root}")
            for file_path in self.ctx.device_root.rglob("*"):
                if file_path.is_file():
                    relative_path = file_path.relative_to(self.ctx.device_root)
                    rows.append(
                        {
                            "path": str(relative_path).replace("\\", "/"),
                            "filename": file_path.name,
                            "size": file_path.stat().st_size,
                            "modified_time": file_path.stat().st_mtime,
                        }
                    )
            self.ctx.diagnostic("INFO", f"Inventory: local scan END files={len(rows)}")

            self.ctx.diagnostic("INFO", f"Inventory: write csv START -> {inventory_path}")
            with inventory_path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=["path", "filename", "size", "modified_time"])
                writer.writeheader()
                writer.writerows(rows)
            self.ctx.diagnostic("INFO", f"Inventory: write csv END -> {inventory_path}")
            self._append_evidence_index_entry(inventory_path, "Logs", "logs", "inventory")

            self.ctx.write_log("extract_file_inventory", "success")
            self.ctx.log("SUCCESS", f"File inventory saved to {inventory_path}")
            return {"status": "success", "path": str(inventory_path), "logs": [self.ctx.log("INFO", "Generating file inventory")]}
        except Exception as exc:
            self.ctx.log("ERROR", f"File inventory generation failed: {exc}")
            return {
                "status": "error",
                "path": str(inventory_path),
                "error": str(exc),
                "logs": [self.ctx.log("ERROR", f"File inventory generation failed: {exc}")],
            }
