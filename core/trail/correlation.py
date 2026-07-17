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
        self._batch_key: Optional[tuple[str, str]] = None
        self._batch_cache: Optional[Dict[str, List[Dict[str, Any]]]] = None

    def begin_batch(self, case_number: str, device_uid: Optional[str] = None) -> None:
        """Load cross-framework correlation rows once per trail build."""
        key = (case_number, device_uid or "")
        if self._batch_key == key and self._batch_cache is not None:
            return
        self._batch_key = key
        self._batch_cache = {
            "downloads_to_browser": self._system.downloads_to_browser_downloads(case_number, device_uid),
            "media_to_messaging": self._system.media_to_messaging_attachments(case_number, device_uid),
            "media_to_browser": self._system.media_to_browser_downloads(case_number, device_uid),
            "media_to_gallery": self._system.media_to_gallery_evidence(case_number, device_uid),
            "wifi_to_browser": self._system.wifi_to_browser_timeline(case_number, device_uid),
            "messaging_contacts": self._investigation.correlation.messaging_contacts_to_accounts(
                case_number, device_uid
            ),
        }

    def end_batch(self) -> None:
        self._batch_key = None
        self._batch_cache = None

    def enrich_trail(
        self, trail: ForensicTrail, case_number: str, device_uid: Optional[str] = None
    ) -> ForensicTrail:
        """Attach cross-framework artifact links and correlation metadata to ``trail``."""
        links: List[TrailArtifactLink] = []
        seen: Set[tuple] = set()
        cache = self._batch_cache
        if cache is None:
            self.begin_batch(case_number, device_uid)
            cache = self._batch_cache or {}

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

        trail_evidence = set(trail.evidence_ids)
        trail_timelines = set(trail.timeline_ids)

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

        for row in cache.get("downloads_to_browser", ()):
            evidence_row_id = row.get("evidence_row_id")
            timeline_id = row.get("timeline_id")
            if evidence_row_id in trail_evidence or timeline_id in trail_timelines:
                add_link(
                    TrailArtifactLink(
                        artifact_domain="system",
                        artifact_type="download",
                        correlation_type="browser_download_to_evidence_file",
                        artifact_id=row.get("download_id"),
                        evidence_id=evidence_row_id,
                        timeline_id=timeline_id,
                        metadata=row,
                    )
                )

        for row in cache.get("media_to_messaging", ()):
            media_id = row.get("media_id")
            attachment_id = row.get("attachment_id")
            if media_id in trail_evidence or attachment_id in trail_timelines:
                add_link(
                    TrailArtifactLink(
                        artifact_domain="messaging",
                        artifact_type="attachment",
                        correlation_type="evidence_file_to_messaging_attachment",
                        artifact_id=attachment_id,
                        evidence_id=media_id,
                        metadata=row,
                    )
                )

        for row in cache.get("media_to_browser", ()):
            download_id = row.get("download_id")
            evidence_row_id = row.get("evidence_row_id")
            if evidence_row_id in trail_evidence or download_id in trail_timelines:
                add_link(
                    TrailArtifactLink(
                        artifact_domain="browser",
                        artifact_type="download",
                        correlation_type="evidence_file_to_browser_download",
                        artifact_id=download_id,
                        evidence_id=evidence_row_id,
                        metadata=row,
                    )
                )

        for row in cache.get("media_to_gallery", ()):
            evidence_row_id = row.get("evidence_row_id")
            media_id = row.get("media_id")
            if evidence_row_id in trail_evidence or media_id in trail_timelines:
                add_link(
                    TrailArtifactLink(
                        artifact_domain="evidence",
                        artifact_type="media",
                        correlation_type="media_metadata_to_evidence",
                        evidence_id=evidence_row_id,
                        artifact_id=media_id,
                        metadata=row,
                    )
                )

        for row in cache.get("wifi_to_browser", ()):
            timeline_id = row.get("timeline_id")
            if timeline_id in trail_timelines:
                add_link(
                    TrailArtifactLink(
                        artifact_domain="browser",
                        artifact_type="timeline",
                        correlation_type="timeline_to_browser",
                        timeline_id=timeline_id,
                        metadata=row,
                    )
                )

        if trail.trail_type == "communication":
            for row in cache.get("messaging_contacts", ()):
                participant_id = row.get("participant_id")
                if participant_id in trail_timelines:
                    add_link(
                        TrailArtifactLink(
                            artifact_domain="messaging",
                            artifact_type="account",
                            correlation_type="accounts_to_messaging_applications",
                            artifact_id=participant_id,
                            metadata=row,
                        )
                    )

        self._link_apk_to_installed_app(case_number, device_uid, trail, add_link)
        self._link_search_to_downloads(case_number, device_uid, trail, add_link, cache=cache)

        trail.artifact_links.extend(links)
        trail.metadata.setdefault("correlations", {})
        trail.metadata["correlations"] = {
            "browser_download_to_evidence_file": len(cache.get("downloads_to_browser", ())),
            "evidence_file_to_messaging_attachment": len(cache.get("media_to_messaging", ())),
            "timeline_to_browser": len(cache.get("wifi_to_browser", ())),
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
        *,
        cache: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    ) -> None:
        if trail.trail_type != "browser":
            return
        has_search = any(step.step_type == "search" for step in trail.steps)
        has_download = any(step.step_type in {"download", "file_created"} for step in trail.steps)
        if not (has_search and has_download):
            return
        rows = (cache or {}).get("downloads_to_browser")
        if rows is None:
            rows = self._system.downloads_to_browser_downloads(case_number, device_uid)
        for row in rows:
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
