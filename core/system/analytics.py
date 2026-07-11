"""System analytics API (Phase 7.3.1 foundation -> Phase 7.3.2/7.3.3 real data).

Every summary method here is a read-only, repository-backed aggregation --
no SQL lives in this module (that stays inside the ``database.repositories``
layer) and nothing is ever hardcoded: every count/grouping is computed from
whatever rows the relevant repository actually returns for the requested
``case_number``/``device_uid``, so an empty case yields an empty (but
correctly-shaped) summary rather than a fabricated placeholder.

Fields that only live in a row's ``metadata_json`` (e.g. Wi-Fi's
``is_connected``, an account's ``provider`` classification, a download's
``completion_state``) are parsed out with :func:`_metadata` -- the
dedicated ``wifi_networks``/``accounts``/``downloads_metadata``/... columns
alone do not carry every Phase 7.3.3 field (see ``core/system/models.py``
and ``core/system/parsers/android_system_parser.py`` for why: additive
metadata was chosen over a schema migration).
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any, Dict, List, Optional

from database.repositories.account_repository import AccountRepository
from database.repositories.bluetooth_repository import BluetoothRepository
from database.repositories.device_repository import DeviceRepository
from database.repositories.download_repository import DownloadRepository
from database.repositories.installed_application_repository import InstalledApplicationRepository
from database.repositories.media_repository import DocumentRepository, MediaRepository
from database.repositories.sim_repository import SimRepository
from database.repositories.storage_repository import StorageRepository
from database.repositories.wifi_repository import WifiRepository


def _metadata(row: Dict[str, Any]) -> Dict[str, Any]:
    raw = row.get("metadata_json")
    if not raw:
        return {}
    try:
        return json.loads(raw) or {}
    except (TypeError, ValueError):
        return {}


def _counts(values: List[Optional[str]], *, default_label: str = "Unknown") -> Dict[str, int]:
    counter = Counter(value if value else default_label for value in values)
    return dict(counter.most_common())


class SystemAnalytics:
    """Analytics surface for the System Artifact Framework."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = db_path
        self._application_repository = InstalledApplicationRepository(db_path)
        self._device_repository = DeviceRepository(db_path)
        self._storage_repository = StorageRepository(db_path)
        self._wifi_repository = WifiRepository(db_path)
        self._bluetooth_repository = BluetoothRepository(db_path)
        self._account_repository = AccountRepository(db_path)
        self._sim_repository = SimRepository(db_path)
        self._download_repository = DownloadRepository(db_path)
        self._document_repository = DocumentRepository(db_path)
        self._media_repository = MediaRepository(db_path)

    # -- Phase 7.3.2 ----------------------------------------------------------

    def application_summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        """Installed application counts/inventory from ``installed_applications``."""
        rows = self._application_repository.filter(case_number=case_number, device_uid=device_uid)
        removed = [row for row in rows if row.get("removed_flag")]
        return {
            "total_applications": len(rows) - len(removed),
            "removed_applications": len(removed),
            "applications": [
                {
                    "package_name": row.get("package_name"),
                    "app_label": row.get("app_label"),
                    "version_name": row.get("version_name"),
                    "install_time": row.get("install_time"),
                    "update_time": row.get("update_time"),
                    "removed_flag": bool(row.get("removed_flag")),
                }
                for row in rows
            ],
        }

    def device_summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        """Device information snapshot from ``device_information``."""
        rows = self._device_repository.filter(case_number=case_number, device_uid=device_uid)
        return {
            "snapshot_count": len(rows),
            "device_info": [
                {
                    "info_key": row.get("info_key"),
                    "info_value": row.get("info_value"),
                    "captured_time": row.get("captured_time"),
                }
                for row in rows
            ],
        }

    def storage_summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        """Storage volume usage from ``storage_information``."""
        rows = self._storage_repository.filter(case_number=case_number, device_uid=device_uid)
        return {
            "volume_count": len(rows),
            "total_bytes": sum(row.get("total_bytes") or 0 for row in rows),
            "free_bytes": sum(row.get("free_bytes") or 0 for row in rows),
            "volumes": [
                {
                    "volume_label": row.get("volume_label"),
                    "mount_path": row.get("mount_path"),
                    "total_bytes": row.get("total_bytes"),
                    "free_bytes": row.get("free_bytes"),
                }
                for row in rows
            ],
        }

    # -- Phase 7.3.3 ----------------------------------------------------------

    def wifi_summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        """Wi-Fi network inventory/connection state from ``wifi_networks``."""
        rows = self._wifi_repository.filter(case_number=case_number, device_uid=device_uid)
        networks = []
        configured_count = 0
        connected_count = 0
        security_types: List[Optional[str]] = []
        for row in rows:
            meta = _metadata(row)
            if meta.get("configured"):
                configured_count += 1
            if meta.get("is_connected"):
                connected_count += 1
            security_types.append(row.get("security_type"))
            networks.append(
                {
                    "ssid": row.get("ssid"),
                    "bssid": meta.get("bssid"),
                    "security_type": row.get("security_type"),
                    "priority": meta.get("priority"),
                    "hidden": bool(meta.get("hidden")),
                    "configured": bool(meta.get("configured")),
                    "is_connected": bool(meta.get("is_connected")),
                    "ip_address": meta.get("ip_address"),
                    "gateway": meta.get("gateway"),
                    "dns_servers": meta.get("dns_servers"),
                    "mac_address": meta.get("mac_address"),
                    "last_connected": row.get("last_connected"),
                }
            )
        return {
            "wifi_network_count": len(rows),
            "configured_network_count": configured_count,
            "currently_connected_count": connected_count,
            "by_security_type": _counts(security_types),
            "networks": networks,
        }

    def bluetooth_summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        """Paired/known Bluetooth device inventory from ``bluetooth_devices``."""
        rows = self._bluetooth_repository.filter(case_number=case_number, device_uid=device_uid)
        devices = []
        paired_count = 0
        connected_count = 0
        manufacturers: List[Optional[str]] = []
        for row in rows:
            meta = _metadata(row)
            bonded = str(meta.get("bond_state", "")).upper() == "BONDED"
            if bonded:
                paired_count += 1
            if meta.get("is_connected"):
                connected_count += 1
            if meta.get("manufacturer"):
                manufacturers.append(meta.get("manufacturer"))
            devices.append(
                {
                    "device_name": row.get("device_name"),
                    "device_address": row.get("device_address"),
                    "manufacturer": meta.get("manufacturer"),
                    "device_class": meta.get("device_class"),
                    "bond_state": meta.get("bond_state"),
                    "is_connected": bool(meta.get("is_connected")),
                    "first_paired": meta.get("first_paired"),
                    "last_connected": row.get("last_connected"),
                }
            )
        return {
            "bluetooth_device_count": len(rows),
            "paired_device_count": paired_count,
            "currently_connected_count": connected_count,
            "by_manufacturer": _counts(manufacturers, default_label="Unidentified"),
            "bluetooth_devices": devices,
        }

    def account_summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        """Account metadata inventory from ``accounts`` (never credentials/tokens)."""
        rows = self._account_repository.filter(case_number=case_number, device_uid=device_uid)
        accounts = []
        providers: List[Optional[str]] = []
        sync_enabled_count = 0
        for row in rows:
            meta = _metadata(row)
            provider = meta.get("provider")
            providers.append(provider)
            if row.get("sync_enabled"):
                sync_enabled_count += 1
            accounts.append(
                {
                    "account_name": row.get("account_name"),
                    "account_type": row.get("account_type"),
                    "provider": provider,
                    "sync_enabled": bool(row.get("sync_enabled")),
                }
            )
        return {
            "total_accounts": len(rows),
            "sync_enabled_count": sync_enabled_count,
            "by_provider": _counts(providers, default_label="Unrecognized"),
            "accounts": accounts,
        }

    def sim_summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        """SIM/carrier inventory from ``sim_information`` (metadata only, never credentials)."""
        rows = self._sim_repository.filter(case_number=case_number, device_uid=device_uid)
        sims = []
        active_count = 0
        roaming_count = 0
        carriers: List[Optional[str]] = []
        for row in rows:
            meta = _metadata(row)
            if meta.get("active_state"):
                active_count += 1
            if meta.get("roaming_state"):
                roaming_count += 1
            carriers.append(row.get("carrier_name"))
            sims.append(
                {
                    "carrier_name": row.get("carrier_name"),
                    "phone_number": row.get("phone_number"),
                    "sim_state": row.get("sim_state"),
                    "slot": meta.get("slot"),
                    "mcc": meta.get("mcc"),
                    "mnc": meta.get("mnc"),
                    "country": meta.get("country"),
                    "iccid": meta.get("iccid"),
                    "roaming_state": bool(meta.get("roaming_state")),
                    "active_state": bool(meta.get("active_state")),
                }
            )
        return {
            "sim_count": len(rows),
            "active_sim_count": active_count,
            "roaming_sim_count": roaming_count,
            "by_carrier": _counts(carriers),
            "sims": sims,
        }

    def download_summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        """Downloaded file statistics from ``downloads_metadata``."""
        rows = self._download_repository.filter(case_number=case_number, device_uid=device_uid)
        downloads = []
        completed_count = 0
        interrupted_count = 0
        mime_types: List[Optional[str]] = []
        for row in rows:
            meta = _metadata(row)
            state = meta.get("completion_state") or "completed"
            if state == "interrupted":
                interrupted_count += 1
            else:
                completed_count += 1
            mime_types.append(meta.get("mime_type"))
            downloads.append(
                {
                    "file_name": row.get("file_name"),
                    "file_path": row.get("file_path"),
                    "file_size": row.get("file_size"),
                    "modified_time": row.get("modified_time"),
                    "source_url": row.get("source_url"),
                    "mime_type": meta.get("mime_type"),
                    "completion_state": state,
                }
            )
        return {
            "file_count": len(rows),
            "total_bytes": sum(row.get("file_size") or 0 for row in rows),
            "completed_count": completed_count,
            "interrupted_count": interrupted_count,
            "by_mime_type": _counts(mime_types),
            "downloads": downloads,
        }

    def recent_document_summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        """Recently-accessed document inventory from ``recent_documents``."""
        rows = self._document_repository.filter(case_number=case_number, device_uid=device_uid)
        documents = []
        extensions: List[Optional[str]] = []
        for row in rows:
            meta = _metadata(row)
            extensions.append(meta.get("extension"))
            documents.append(
                {
                    "file_name": row.get("file_name"),
                    "file_path": row.get("file_path"),
                    "file_size": row.get("file_size"),
                    "created_time": row.get("created_time"),
                    "modified_time": row.get("modified_time"),
                    "extension": meta.get("extension"),
                    "mime_type": meta.get("mime_type"),
                }
            )
        return {
            "document_count": len(rows),
            "total_bytes": sum(row.get("file_size") or 0 for row in rows),
            "by_extension": _counts(extensions),
            "documents": documents,
        }

    def media_summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        """Media (image/video/audio) artifact statistics from ``media_metadata``."""
        rows = self._media_repository.filter(case_number=case_number, device_uid=device_uid)
        media_types: List[Optional[str]] = []
        with_gps_count = 0
        for row in rows:
            meta = _metadata(row)
            media_types.append(row.get("media_type"))
            if meta.get("gps"):
                with_gps_count += 1
        return {
            "media_count": len(rows),
            "total_bytes": sum(row.get("file_size") or 0 for row in rows),
            "with_gps_count": with_gps_count,
            "by_media_type": _counts(media_types),
            "media": [
                {
                    "file_name": row.get("file_name"),
                    "file_path": row.get("file_path"),
                    "media_type": row.get("media_type"),
                    "file_size": row.get("file_size"),
                    "created_time": row.get("created_time"),
                    "modified_time": row.get("modified_time"),
                    **_metadata(row),
                }
                for row in rows
            ],
        }

    def overall_summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        """Every Phase 7.3.2/7.3.3 summary combined -- one call for the full System Framework picture."""
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "application_summary": self.application_summary(case_number, device_uid),
            "device_summary": self.device_summary(case_number, device_uid),
            "storage_summary": self.storage_summary(case_number, device_uid),
            "wifi_summary": self.wifi_summary(case_number, device_uid),
            "bluetooth_summary": self.bluetooth_summary(case_number, device_uid),
            "account_summary": self.account_summary(case_number, device_uid),
            "sim_summary": self.sim_summary(case_number, device_uid),
            "download_summary": self.download_summary(case_number, device_uid),
            "recent_document_summary": self.recent_document_summary(case_number, device_uid),
            "media_summary": self.media_summary(case_number, device_uid),
        }

    def summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        """Backward-compatible alias for :meth:`overall_summary`."""
        return self.overall_summary(case_number, device_uid)
