"""Framework-native system artifact dataclasses (Phase 7.3.1 foundation).

These models are the only vocabulary a :class:`~core.system.parser_base.SystemParser`
implementation may return. No SQL and no repository-specific fields live
here -- persistence field mapping is the job of ``to_fields()`` on each
dataclass, mirroring the Browser/Messaging framework conventions.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class SystemSource:
    """Parent record every artifact in one parsed batch links back to."""

    case_number: str
    device_uid: str
    source_key: str
    external_source_id: str
    source_name: Optional[str] = None
    source_path: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self) -> Dict[str, Any]:
        return {
            "case_number": self.case_number,
            "device_uid": self.device_uid,
            "source_key": self.source_key,
            "external_source_id": self.external_source_id,
            "source_name": self.source_name,
            "source_path": self.source_path,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class InstalledApplication:
    external_application_id: str
    package_name: str
    app_label: Optional[str] = None
    version_name: Optional[str] = None
    install_time: Optional[str] = None
    update_time: Optional[str] = None
    removed_flag: int = 0
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, source_key: str, source_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "source_key": source_key,
            "source_id": source_id,
            "external_application_id": self.external_application_id,
            "package_name": self.package_name,
            "app_label": self.app_label,
            "version_name": self.version_name,
            "install_time": self.install_time,
            "update_time": self.update_time,
            "removed_flag": self.removed_flag,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class ApplicationPermission:
    external_permission_id: str
    package_name: str
    permission_name: str
    granted_flag: int = 1
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, source_key: str, source_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "source_key": source_key,
            "source_id": source_id,
            "external_permission_id": self.external_permission_id,
            "package_name": self.package_name,
            "permission_name": self.permission_name,
            "granted_flag": self.granted_flag,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class DeviceInfo:
    external_device_info_id: str
    info_key: str
    info_value: Optional[str] = None
    captured_time: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, source_key: str, source_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "source_key": source_key,
            "source_id": source_id,
            "external_device_info_id": self.external_device_info_id,
            "info_key": self.info_key,
            "info_value": self.info_value,
            "captured_time": self.captured_time,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class StorageVolume:
    external_storage_id: str
    volume_label: Optional[str] = None
    mount_path: Optional[str] = None
    total_bytes: Optional[int] = None
    free_bytes: Optional[int] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, source_key: str, source_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "source_key": source_key,
            "source_id": source_id,
            "external_storage_id": self.external_storage_id,
            "volume_label": self.volume_label,
            "mount_path": self.mount_path,
            "total_bytes": self.total_bytes,
            "free_bytes": self.free_bytes,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class WifiNetwork:
    external_wifi_id: str
    ssid: str
    security_type: Optional[str] = None
    last_connected: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, source_key: str, source_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "source_key": source_key,
            "source_id": source_id,
            "external_wifi_id": self.external_wifi_id,
            "ssid": self.ssid,
            "security_type": self.security_type,
            "last_connected": self.last_connected,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class BluetoothDevice:
    external_bluetooth_id: str
    device_name: Optional[str] = None
    device_address: Optional[str] = None
    last_connected: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, source_key: str, source_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "source_key": source_key,
            "source_id": source_id,
            "external_bluetooth_id": self.external_bluetooth_id,
            "device_name": self.device_name,
            "device_address": self.device_address,
            "last_connected": self.last_connected,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class AccountInfo:
    external_account_id: str
    account_type: Optional[str] = None
    account_name: Optional[str] = None
    sync_enabled: Optional[int] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, source_key: str, source_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "source_key": source_key,
            "source_id": source_id,
            "external_account_id": self.external_account_id,
            "account_type": self.account_type,
            "account_name": self.account_name,
            "sync_enabled": self.sync_enabled,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class SimInfo:
    external_sim_id: str
    carrier_name: Optional[str] = None
    sim_serial: Optional[str] = None
    phone_number: Optional[str] = None
    sim_state: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, source_key: str, source_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "source_key": source_key,
            "source_id": source_id,
            "external_sim_id": self.external_sim_id,
            "carrier_name": self.carrier_name,
            "sim_serial": self.sim_serial,
            "phone_number": self.phone_number,
            "sim_state": self.sim_state,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class DownloadArtifact:
    external_download_id: str
    file_name: str
    file_path: Optional[str] = None
    file_size: Optional[int] = None
    modified_time: Optional[str] = None
    source_url: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, source_key: str, source_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "source_key": source_key,
            "source_id": source_id,
            "external_download_id": self.external_download_id,
            "file_name": self.file_name,
            "file_path": self.file_path,
            "file_size": self.file_size,
            "modified_time": self.modified_time,
            "source_url": self.source_url,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class RecentDocument:
    external_document_id: str
    file_name: str
    file_path: Optional[str] = None
    file_size: Optional[int] = None
    created_time: Optional[str] = None
    modified_time: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, source_key: str, source_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "source_key": source_key,
            "source_id": source_id,
            "external_document_id": self.external_document_id,
            "file_name": self.file_name,
            "file_path": self.file_path,
            "file_size": self.file_size,
            "created_time": self.created_time,
            "modified_time": self.modified_time,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class MediaArtifact:
    external_media_id: str
    file_name: str
    file_path: Optional[str] = None
    media_type: Optional[str] = None
    file_size: Optional[int] = None
    created_time: Optional[str] = None
    modified_time: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, source_key: str, source_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "source_key": source_key,
            "source_id": source_id,
            "external_media_id": self.external_media_id,
            "file_name": self.file_name,
            "file_path": self.file_path,
            "media_type": self.media_type,
            "file_size": self.file_size,
            "created_time": self.created_time,
            "modified_time": self.modified_time,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class SystemTimelineEvent:
    """One timeline event a :class:`~core.system.parser_base.SystemParser` can emit.

    Kept as a framework model (rather than only living on the engine) so
    future parsers construct it the same way :class:`InstalledApplication`
    or :class:`WifiNetwork` are constructed -- no SQL, no direct
    ``timeline_events`` table access.
    """

    external_event_id: str
    event_type: str
    title: str
    event_timestamp_utc: str
    dedup_key: str
    description: Optional[str] = None
    evidence_id: Optional[int] = None
    artifact_type: str = "system"
    category: str = "System"
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, source_key: str, source_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "source_key": source_key,
            "source_id": source_id,
            "external_event_id": self.external_event_id,
            "event_type": self.event_type,
            "title": self.title,
            "description": self.description,
            "event_time": self.event_timestamp_utc,
            "dedup_key": self.dedup_key,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class ParsedSystemSource:
    """Everything one :meth:`~core.system.parser_base.SystemParser.parse` call produced."""

    source: SystemSource
    applications: List[InstalledApplication] = field(default_factory=list)
    permissions: List[ApplicationPermission] = field(default_factory=list)
    device_info: List[DeviceInfo] = field(default_factory=list)
    storage_volumes: List[StorageVolume] = field(default_factory=list)
    wifi_networks: List[WifiNetwork] = field(default_factory=list)
    bluetooth_devices: List[BluetoothDevice] = field(default_factory=list)
    accounts: List[AccountInfo] = field(default_factory=list)
    sim_info: List[SimInfo] = field(default_factory=list)
    downloads: List[DownloadArtifact] = field(default_factory=list)
    documents: List[RecentDocument] = field(default_factory=list)
    media: List[MediaArtifact] = field(default_factory=list)
