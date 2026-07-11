"""Cross-framework trail correlation (Phase 7.5).

Builds on the Investigation Engine and per-framework correlation engines
to discover relationships that enrich reconstructed trails. No new SQL --
every link comes from existing repository/engine methods.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Set

from core.browser.correlation import BrowserCorrelationEngine
from core.investigation.engine import InvestigationEngine
from core.system.correlation import SystemCorrelationEngine
from core.trail.models import ForensicTrail, TrailArtifactLink
from database.repositories.evidence_repository import EvidenceRepository
from database.repositories.installed_application_repository import InstalledApplicationRepository


class TrailCorrelationEngine:
    """Detect cross-framework relationships and attach them to trails."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self._investigation = InvestigationEngine(db_path)
        self._system = SystemCorrelationEngine(db_path)
        self._browser = BrowserCorrelationEngine(db_path)
        self._evidence = EvidenceRepository(db_path)
        self._applications = InstalledApplicationRepository(db_path)

    def enrich_trail(
        self, trail: ForensicTrail, case_number: str, device_uid: Optional[str] = None
    ) -> ForensicTrail:
        """Attach cross-framework artifact links and correlation metadata to ``trail``."""
        links: List[TrailArtifactLink] = []
        seen: Set[tuple] = set()

        def add_link(link: TrailArtifactLink) -> None:
            key = (
                link.correlation_type,
                link.artifact_domain,
                link.evidence_id,
                link.timeline_id,
                link.artifact_id,
            )
            if key in seen:
                return
            seen.add(key)
            links.append(link)

        for evidence_id in trail.evidence_ids:
            for related in self._investigation.evidence_relationships.related_artifacts(
                evidence_id, case_number, device_uid
            ):
                add_link(
                    TrailArtifactLink(
                        artifact_domain=related.domain,
                        artifact_type=related.artifact_type,
                        correlation_type="evidence_cross_reference",
                        evidence_id=evidence_id,
                        metadata={"primary_text": related.primary_text},
                    )
                )

        for row in self._system.downloads_to_browser_downloads(case_number, device_uid):
            add_link(
                TrailArtifactLink(
                    artifact_domain="system",
                    artifact_type="download",
                    correlation_type="browser_download_to_evidence_file",
                    artifact_id=row.get("download_id"),
                    metadata=row,
                )
            )

        for row in self._system.media_to_messaging_attachments(case_number, device_uid):
            add_link(
                TrailArtifactLink(
                    artifact_domain="messaging",
                    artifact_type="attachment",
                    correlation_type="evidence_file_to_messaging_attachment",
                    artifact_id=row.get("attachment_id"),
                    evidence_id=row.get("media_id"),
                    metadata=row,
                )
            )

        for row in self._system.media_to_browser_downloads(case_number, device_uid):
            add_link(
                TrailArtifactLink(
                    artifact_domain="browser",
                    artifact_type="download",
                    correlation_type="evidence_file_to_browser_download",
                    artifact_id=row.get("download_id"),
                    metadata=row,
                )
            )

        for row in self._system.media_to_gallery_evidence(case_number, device_uid):
            add_link(
                TrailArtifactLink(
                    artifact_domain="evidence",
                    artifact_type="media",
                    correlation_type="media_metadata_to_evidence",
                    evidence_id=row.get("evidence_row_id"),
                    artifact_id=row.get("media_id"),
                    metadata=row,
                )
            )

        for row in self._system.wifi_to_browser_timeline(case_number, device_uid):
            add_link(
                TrailArtifactLink(
                    artifact_domain="browser",
                    artifact_type="timeline",
                    correlation_type="timeline_to_browser",
                    timeline_id=row.get("timeline_id"),
                    metadata=row,
                )
            )

        for row in self._investigation.correlation.messaging_contacts_to_accounts(case_number, device_uid):
            add_link(
                TrailArtifactLink(
                    artifact_domain="messaging",
                    artifact_type="account",
                    correlation_type="accounts_to_messaging_applications",
                    artifact_id=row.get("participant_id"),
                    metadata=row,
                )
            )

        self._link_apk_to_installed_app(case_number, device_uid, trail, add_link)
        self._link_search_to_downloads(case_number, device_uid, trail, add_link)

        trail.artifact_links.extend(links)
        trail.metadata.setdefault("correlations", {})
        trail.metadata["correlations"] = {
            "browser_download_to_evidence_file": len(self._system.downloads_to_browser_downloads(case_number, device_uid)),
            "evidence_file_to_messaging_attachment": len(
                self._system.media_to_messaging_attachments(case_number, device_uid)
            ),
            "timeline_to_browser": len(self._system.wifi_to_browser_timeline(case_number, device_uid)),
        }
        return trail

    def _link_apk_to_installed_app(
        self,
        case_number: str,
        device_uid: Optional[str],
        trail: ForensicTrail,
        add_link,
    ) -> None:
        if trail.trail_type not in {"installation", "application"}:
            return
        apps = self._applications.filter(case_number=case_number, device_uid=device_uid)
        package_names = {app.get("package_name") for app in apps if app.get("package_name")}
        for step in trail.steps:
            package = step.metadata.get("package_name") or step.metadata.get("app_key")
            if package and package in package_names:
                add_link(
                    TrailArtifactLink(
                        artifact_domain="system",
                        artifact_type="application",
                        correlation_type="apk_to_installed_application",
                        metadata={"package_name": package, "step_type": step.step_type},
                    )
                )

    def _link_search_to_downloads(
        self,
        case_number: str,
        device_uid: Optional[str],
        trail: ForensicTrail,
        add_link,
    ) -> None:
        if trail.trail_type != "browser":
            return
        has_search = any(step.step_type == "search" for step in trail.steps)
        has_download = any(step.step_type in {"download", "file_created"} for step in trail.steps)
        if not (has_search and has_download):
            return
        for row in self._system.downloads_to_browser_downloads(case_number, device_uid):
            add_link(
                TrailArtifactLink(
                    artifact_domain="browser",
                    artifact_type="download",
                    correlation_type="browser_search_to_downloaded_file",
                    metadata=row,
                )
            )

    def summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "system": self._system.summary(case_number, device_uid),
            "browser": self._browser.summary(case_number, device_uid),
            "investigation": self._investigation.correlation.summary(case_number, device_uid),
            "duplicate_files": [
                group.to_dict()
                for group in self._investigation.evidence_relationships.duplicate_files(case_number, device_uid)
            ],
        }
