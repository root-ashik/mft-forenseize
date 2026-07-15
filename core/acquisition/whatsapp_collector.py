"""WhatsApp artifact collector.

Delegates acquisition to :class:`core.acquisition.whatsapp.acquisition_engine.WhatsAppAcquisitionEngine`
(Phase 5.2). Parsing is handled separately by
:class:`~core.messaging.parsers.whatsapp_parser.WhatsAppParser`.
"""

from __future__ import annotations

from typing import Any, Dict, List

from core.acquisition.base import BaseCollector
from core.acquisition.whatsapp.acquisition_engine import WhatsAppAcquisitionEngine
from core.messaging.whatsapp_config import artifact_targets, iter_active_packages


class WhatsAppCollector(BaseCollector):
    """Discover and acquire WhatsApp artifacts without parsing databases."""

    name = "whatsapp_media"
    label = "WhatsApp"

    def get_remote_roots(self) -> List[str]:
        roots: List[str] = []
        probe = self.ctx.path_probe
        for package in iter_active_packages():
            for target in artifact_targets(
                self.ctx.storage_root,
                package,
                android_profile=self.ctx.android_profile,
                storage_layout=self.ctx.storage_layout,
            ):
                roots.extend(target.remote_paths)
        if probe is not None:
            return probe.dedupe_paths(roots)
        return roots

    def collect(self) -> Dict[str, Any]:
        engine = WhatsAppAcquisitionEngine(self.ctx, include_business=True)
        result = engine.run()
        return {
            "status": result.get("status", "partial"),
            "path": result.get("path", str(self.ctx.evidence_root)),
            "discovery_summary": result.get("report_paths", {}).get("whatsapp_acquisition_summary", ""),
            "artifacts_discovered": result.get("queue_size", 0),
            "artifacts_acquired": result.get("artifacts_acquired", 0),
            "artifacts_inaccessible": [
                warning for warning in result.get("warnings", []) if "Sandbox" in warning or "Missing" in warning
            ],
            "parser_ready_count": result.get("parser_ready_count", 0),
            "summary": result.get("summary", {}),
            "report_paths": result.get("report_paths", {}),
            "warnings": result.get("warnings", []),
        }
