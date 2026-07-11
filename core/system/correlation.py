"""Cross-domain system artifact correlation engine (Phase 7.3.3).

Mirrors :class:`~core.browser.correlation.BrowserCorrelationEngine`: a thin,
read-only facade over :class:`~database.repositories.system_correlation_repository.SystemCorrelationRepository`
so :class:`~core.system.engine.SystemEngine` (and any future UI) has one
place to ask "how does this system artifact relate to evidence acquired by
another framework" without ever holding a raw SQL connection itself.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from database.repositories.system_correlation_repository import SystemCorrelationRepository


class SystemCorrelationEngine:
    """Correlate system artifacts against downloads, media, messaging, and browser data."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.repository = SystemCorrelationRepository(db_path)

    def summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "downloads_to_browser_downloads": self.downloads_to_browser_downloads(case_number, device_uid),
            "downloads_to_messaging_attachments": self.downloads_to_messaging_attachments(case_number, device_uid),
            "media_to_messaging_attachments": self.media_to_messaging_attachments(case_number, device_uid),
            "media_to_browser_downloads": self.media_to_browser_downloads(case_number, device_uid),
            "media_to_gallery_evidence": self.media_to_gallery_evidence(case_number, device_uid),
            "accounts_to_installed_applications": self.accounts_to_installed_applications(case_number, device_uid),
            "accounts_to_messaging_applications": self.accounts_to_messaging_applications(case_number, device_uid),
            "wifi_to_browser_timeline": self.wifi_to_browser_timeline(case_number, device_uid),
            "sim_to_device_profile": self.sim_to_device_profile(case_number, device_uid),
        }

    def downloads_to_browser_downloads(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.downloads_to_browser_downloads(case_number, device_uid)

    def downloads_to_messaging_attachments(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.downloads_to_messaging_attachments(case_number, device_uid)

    def media_to_messaging_attachments(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.media_to_messaging_attachments(case_number, device_uid)

    def media_to_browser_downloads(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.media_to_browser_downloads(case_number, device_uid)

    def media_to_gallery_evidence(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.media_to_gallery_evidence(case_number, device_uid)

    def accounts_to_installed_applications(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.accounts_to_installed_applications(case_number, device_uid)

    def accounts_to_messaging_applications(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.accounts_to_messaging_applications(case_number, device_uid)

    def wifi_to_browser_timeline(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.wifi_to_browser_timeline(case_number, device_uid)

    def sim_to_device_profile(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.sim_to_device_profile(case_number, device_uid)
