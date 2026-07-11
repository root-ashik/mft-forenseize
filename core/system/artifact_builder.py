"""Deduplicated persistence for system sources and normalized artifacts.

Dispatches each artifact list on a :class:`~core.system.models.ParsedSystemSource`
to its dedicated repository (mirrors ``BrowserArtifactBuilder``, but each
system artifact type gets its own named repository per the Phase 7.3.1
spec instead of one shared multi-table repository).

This is also where "was this artifact ever seen before, and if so did it
meaningfully change" is decided (Phase 7.3.2/7.3.3): a
:class:`~core.system.parser_base.SystemParser` never touches the database,
so it cannot know whether a Wi-Fi network is being seen for the first time
or is a re-acquisition of an already-known network with a newer
``last_connected`` timestamp. The builder resolves that here (via
:meth:`~database.repositories._system_artifact_base.BaseSystemArtifactRepository.upsert_with_diff`)
and emits the corresponding ``*_detected``/``*_changed``/``*_modified``/
``*_connected``/``*_disconnected``/``*_paired``/``*_saved``/``*_added``/
``*_updated``/``*_inserted``/``*_removed``/``*_completed``/
``*_interrupted``/``*_recent`` timeline event.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

from core.system.models import ParsedSystemSource, SystemTimelineEvent
from core.system.parser_base import ParsedSystemData
from database.repositories.account_repository import AccountRepository
from database.repositories.bluetooth_repository import BluetoothRepository
from database.repositories.device_repository import DeviceRepository
from database.repositories.download_repository import DownloadRepository
from database.repositories.installed_application_repository import InstalledApplicationRepository
from database.repositories.media_repository import DocumentRepository, MediaRepository
from database.repositories.permission_repository import PermissionRepository
from database.repositories.sim_repository import SimRepository
from database.repositories.storage_repository import StorageRepository
from database.repositories.system_source_repository import SystemRepository
from database.repositories.wifi_repository import WifiRepository


@dataclass
class StoredSourceResult:
    source: Dict[str, Any]
    new_applications: int = 0
    new_permissions: int = 0
    new_device_info: int = 0
    new_storage_volumes: int = 0
    new_wifi_networks: int = 0
    new_bluetooth_devices: int = 0
    new_accounts: int = 0
    new_sim_info: int = 0
    new_downloads: int = 0
    new_documents: int = 0
    new_media: int = 0
    timeline_events: List[SystemTimelineEvent] = field(default_factory=list)

    @property
    def new_artifacts(self) -> int:
        return (
            self.new_applications
            + self.new_permissions
            + self.new_device_info
            + self.new_storage_volumes
            + self.new_wifi_networks
            + self.new_bluetooth_devices
            + self.new_accounts
            + self.new_sim_info
            + self.new_downloads
            + self.new_documents
            + self.new_media
        )


@dataclass
class StoredSystemResult:
    sources: List[StoredSourceResult] = field(default_factory=list)
    new_artifacts: int = 0
    timeline_events: List[SystemTimelineEvent] = field(default_factory=list)


def _dedup_key(kind: str, source_key: str, external_id: str, discriminator: str = "") -> str:
    suffix = f":{discriminator}" if discriminator else ""
    return f"system:{source_key}:{kind}:{external_id}{suffix}"


class SystemArtifactBuilder:
    """Dependency-ordered storage for :class:`~core.system.parser_base.ParsedSystemData`."""

    def __init__(self, db_path=None) -> None:
        self.source_repository = SystemRepository(db_path)
        self.application_repository = InstalledApplicationRepository(db_path)
        self.permission_repository = PermissionRepository(db_path)
        self.device_repository = DeviceRepository(db_path)
        self.storage_repository = StorageRepository(db_path)
        self.wifi_repository = WifiRepository(db_path)
        self.bluetooth_repository = BluetoothRepository(db_path)
        self.account_repository = AccountRepository(db_path)
        self.sim_repository = SimRepository(db_path)
        self.download_repository = DownloadRepository(db_path)
        self.document_repository = DocumentRepository(db_path)
        self.media_repository = MediaRepository(db_path)

    def upsert_source(self, source) -> Dict[str, Any]:
        existing = self.source_repository.find_by_external_id(
            source.case_number,
            source.device_uid,
            source.source_key,
            source.external_source_id,
        )
        if existing:
            updates = {
                key: value
                for key, value in source.to_fields().items()
                if key not in {"case_number", "device_uid", "source_key", "external_source_id", "created_at"}
                and value is not None
            }
            return self.source_repository.update(existing["source_id"], updates) or existing
        return self.source_repository.insert(source.to_fields())

    def store_source(self, parsed_source: ParsedSystemSource) -> StoredSourceResult:
        source = parsed_source.source
        stored_source = self.upsert_source(source)
        source_id = stored_source["source_id"]
        scope = dict(case_number=source.case_number, device_uid=source.device_uid, source_key=source.source_key, source_id=source_id)
        stored = StoredSourceResult(source=stored_source)

        for entry in parsed_source.applications:
            event = self._store_application(entry, scope, stored)
            if event:
                stored.timeline_events.append(event)
        if parsed_source.applications:
            stored.timeline_events.extend(
                self._detect_removed_applications(scope, {entry.external_application_id for entry in parsed_source.applications})
            )

        for entry in parsed_source.permissions:
            _, created = self.permission_repository.upsert(entry.to_fields(**scope))
            if created:
                stored.new_permissions += 1

        for entry in parsed_source.device_info:
            row, created, changed = self.device_repository.upsert_with_diff(entry.to_fields(**scope), watch_fields=("info_value",))
            if created:
                stored.new_device_info += 1
            if created or changed:
                stored.timeline_events.append(
                    self._event(
                        "device_snapshot",
                        source.source_key,
                        entry.external_device_info_id,
                        title=f"Device Snapshot: {entry.info_key}",
                        description=entry.info_value,
                        evidence_id=entry.evidence_id,
                        timestamp=entry.captured_time,
                        discriminator=str(entry.info_value),
                    )
                )

        for entry in parsed_source.storage_volumes:
            row, created, changed = self.storage_repository.upsert_with_diff(
                entry.to_fields(**scope), watch_fields=("free_bytes", "total_bytes")
            )
            if created:
                stored.new_storage_volumes += 1
            if created or changed:
                stored.timeline_events.append(
                    self._event(
                        "storage_detected",
                        source.source_key,
                        entry.external_storage_id,
                        title=f"Storage Volume: {entry.volume_label or entry.mount_path}",
                        description=f"{entry.free_bytes or 0} bytes free of {entry.total_bytes or 0}",
                        evidence_id=entry.evidence_id,
                        discriminator=str(entry.free_bytes),
                    )
                )

        for entry in parsed_source.wifi_networks:
            stored.timeline_events.extend(self._store_wifi(entry, scope, stored, source.source_key))

        for entry in parsed_source.bluetooth_devices:
            stored.timeline_events.extend(self._store_bluetooth(entry, scope, stored, source.source_key))

        for entry in parsed_source.accounts:
            row, created, changed = self.account_repository.upsert_with_diff(
                entry.to_fields(**scope), watch_fields=("sync_enabled", "account_name")
            )
            if created:
                stored.new_accounts += 1
                stored.timeline_events.append(
                    self._event(
                        "account_added",
                        source.source_key,
                        entry.external_account_id,
                        title=f"Account Added: {entry.account_name or entry.account_type}",
                        description=entry.account_type,
                        evidence_id=entry.evidence_id,
                    )
                )
            elif changed:
                stored.timeline_events.append(
                    self._event(
                        "account_updated",
                        source.source_key,
                        entry.external_account_id,
                        title=f"Account Updated: {entry.account_name or entry.account_type}",
                        description=entry.account_type,
                        evidence_id=entry.evidence_id,
                        discriminator=f"{entry.account_name}:{entry.sync_enabled}",
                    )
                )
        if parsed_source.accounts:
            stored.timeline_events.extend(
                self._detect_removed_accounts(scope, {entry.external_account_id for entry in parsed_source.accounts})
            )

        for entry in parsed_source.sim_info:
            row, created, changed = self.sim_repository.upsert_with_diff(
                entry.to_fields(**scope), watch_fields=("sim_serial", "carrier_name", "sim_state")
            )
            if created:
                stored.new_sim_info += 1
            if created or changed:
                stored.timeline_events.append(
                    self._event(
                        "sim_inserted",
                        source.source_key,
                        entry.external_sim_id,
                        title="SIM Inserted",
                        description=entry.carrier_name,
                        evidence_id=entry.evidence_id,
                        discriminator=f"{entry.sim_serial}:{entry.sim_state}",
                    )
                )
        if parsed_source.sim_info:
            stored.timeline_events.extend(
                self._detect_removed_sims(scope, {entry.external_sim_id for entry in parsed_source.sim_info})
            )

        for entry in parsed_source.downloads:
            stored.timeline_events.extend(self._store_download(entry, scope, stored, source.source_key))

        for entry in parsed_source.documents:
            row, created, changed = self.document_repository.upsert_with_diff(
                entry.to_fields(**scope), watch_fields=("modified_time", "file_size")
            )
            if created:
                stored.new_documents += 1
            if created or changed:
                stored.timeline_events.append(
                    self._event(
                        "document_opened" if created else "document_recent",
                        source.source_key,
                        entry.external_document_id,
                        title=entry.file_name,
                        description=entry.file_path,
                        evidence_id=entry.evidence_id,
                        timestamp=entry.modified_time,
                        discriminator=str(entry.modified_time),
                    )
                )

        for entry in parsed_source.media:
            row, created, changed = self.media_repository.upsert_with_diff(
                entry.to_fields(**scope), watch_fields=("modified_time", "file_size")
            )
            if created:
                stored.new_media += 1
            if created or changed:
                stored.timeline_events.append(
                    self._event(
                        "media_created" if created else "media_modified",
                        source.source_key,
                        entry.external_media_id,
                        title=entry.file_name,
                        description=entry.media_type,
                        evidence_id=entry.evidence_id,
                        timestamp=entry.modified_time,
                        discriminator=str(entry.modified_time),
                    )
                )

        return stored

    def store(self, parsed_data: ParsedSystemData) -> StoredSystemResult:
        result = StoredSystemResult()
        for parsed_source in parsed_data.sources:
            stored_source = self.store_source(parsed_source)
            result.sources.append(stored_source)
            result.new_artifacts += stored_source.new_artifacts
            result.timeline_events.extend(stored_source.timeline_events)
        return result

    # -- per-type helpers with intrinsic (parser-known) event type choice ---

    def _store_application(self, entry, scope: Dict[str, Any], stored: StoredSourceResult) -> Optional[SystemTimelineEvent]:
        row, created, changed = self.application_repository.upsert_with_diff(
            entry.to_fields(**scope), watch_fields=("version_name", "update_time")
        )
        if created:
            stored.new_applications += 1
            return self._event(
                "application_installed",
                scope["source_key"],
                entry.external_application_id,
                title=entry.app_label or entry.package_name,
                description=entry.version_name,
                evidence_id=entry.evidence_id,
                timestamp=entry.install_time,
            )
        if changed:
            return self._event(
                "application_updated",
                scope["source_key"],
                entry.external_application_id,
                title=entry.app_label or entry.package_name,
                description=entry.version_name,
                evidence_id=entry.evidence_id,
                timestamp=entry.update_time,
                discriminator=str(entry.version_name),
            )
        return None

    def _detect_removed_applications(self, scope: Dict[str, Any], seen_external_ids: set) -> List[SystemTimelineEvent]:
        events: List[SystemTimelineEvent] = []
        for row in self.application_repository.filter(
            case_number=scope["case_number"], device_uid=scope["device_uid"], source_key=scope["source_key"], source_id=scope["source_id"]
        ):
            if row["external_application_id"] in seen_external_ids or row.get("removed_flag"):
                continue
            self.application_repository.upsert(
                {
                    "case_number": row["case_number"],
                    "device_uid": row["device_uid"],
                    "source_key": row["source_key"],
                    "source_id": row["source_id"],
                    "external_application_id": row["external_application_id"],
                    "package_name": row["package_name"],
                    "app_label": row.get("app_label"),
                    "version_name": row.get("version_name"),
                    "install_time": row.get("install_time"),
                    "update_time": row.get("update_time"),
                    "removed_flag": 1,
                    "evidence_id": row.get("evidence_id"),
                    "metadata_json": row.get("metadata_json"),
                    "created_at": row.get("created_at"),
                }
            )
            events.append(
                self._event(
                    "application_removed",
                    scope["source_key"],
                    row["external_application_id"],
                    title=row.get("app_label") or row.get("package_name"),
                    evidence_id=row.get("evidence_id"),
                )
            )
        return events

    def _detect_removed_accounts(self, scope: Dict[str, Any], seen_external_ids: set) -> List[SystemTimelineEvent]:
        """Any account row stored for this source but absent from this pass is "removed".

        No in-memory state or a ``removed_flag`` column is needed: the row's
        mere existence for this exact ``source_id`` proves a prior parse
        (this run or an earlier one) observed it, and the fixed
        (non-discriminated) ``account_removed`` dedup key means re-running
        this on an already-detected removal is a harmless no-op --
        :meth:`~database.repositories.timeline_repository.TimelineRepository.bulk_insert_events`
        silently skips the duplicate ``dedup_key``.
        """
        events: List[SystemTimelineEvent] = []
        for row in self.account_repository.filter(
            case_number=scope["case_number"], device_uid=scope["device_uid"], source_key=scope["source_key"], source_id=scope["source_id"]
        ):
            if row["external_account_id"] in seen_external_ids:
                continue
            events.append(
                self._event(
                    "account_removed",
                    scope["source_key"],
                    row["external_account_id"],
                    title=row.get("account_name") or row.get("account_type"),
                    evidence_id=row.get("evidence_id"),
                )
            )
        return events

    def _detect_removed_sims(self, scope: Dict[str, Any], seen_external_ids: set) -> List[SystemTimelineEvent]:
        """Mirror :meth:`_detect_removed_accounts`: a SIM slot absent from this pass was removed."""
        events: List[SystemTimelineEvent] = []
        for row in self.sim_repository.filter(
            case_number=scope["case_number"], device_uid=scope["device_uid"], source_key=scope["source_key"], source_id=scope["source_id"]
        ):
            if row["external_sim_id"] in seen_external_ids:
                continue
            events.append(
                self._event(
                    "sim_removed",
                    scope["source_key"],
                    row["external_sim_id"],
                    title="SIM Removed",
                    description=row.get("carrier_name"),
                    evidence_id=row.get("evidence_id"),
                )
            )
        return events

    @staticmethod
    def _previous_metadata(existing: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not existing or not existing.get("metadata_json"):
            return {}
        try:
            return json.loads(existing["metadata_json"]) or {}
        except (TypeError, ValueError):
            return {}

    def _store_wifi(self, entry, scope: Dict[str, Any], stored: StoredSourceResult, source_key: str) -> List[SystemTimelineEvent]:
        """Emit ``wifi_saved``/``wifi_connected``/``wifi_disconnected``.

        ``is_connected`` (set by :func:`~core.system.parsers.readers.parse_wifi_dumpsys`
        from the dump's live ``mWifiInfo`` association) is not a watched
        column -- it only lives in ``metadata_json`` -- so the previous
        row's ``metadata_json`` is read *before* the upsert to detect a
        True->False/False->True transition across two acquisitions of the
        same network.
        """
        fields = entry.to_fields(**scope)
        previous = self.wifi_repository.find_existing(fields)
        previous_connected = bool(self._previous_metadata(previous).get("is_connected"))
        row, created, changed = self.wifi_repository.upsert_with_diff(fields, watch_fields=("last_connected",))
        is_connected = bool(entry.metadata.get("is_connected"))

        events: List[SystemTimelineEvent] = []
        if created:
            stored.new_wifi_networks += 1
            if entry.metadata.get("configured"):
                events.append(
                    self._event(
                        "wifi_saved",
                        source_key,
                        entry.external_wifi_id,
                        title=entry.ssid,
                        description=entry.security_type,
                        evidence_id=entry.evidence_id,
                        timestamp=entry.last_connected,
                    )
                )
            if is_connected:
                events.append(
                    self._event(
                        "wifi_connected",
                        source_key,
                        entry.external_wifi_id,
                        title=entry.ssid,
                        description=entry.security_type,
                        evidence_id=entry.evidence_id,
                        timestamp=entry.last_connected,
                        discriminator="initial-connect",
                    )
                )
            return events

        if is_connected and not previous_connected:
            events.append(
                self._event(
                    "wifi_connected",
                    source_key,
                    entry.external_wifi_id,
                    title=entry.ssid,
                    description=entry.security_type,
                    evidence_id=entry.evidence_id,
                    timestamp=entry.last_connected,
                    discriminator=str(entry.last_connected) or "connect",
                )
            )
        elif previous_connected and not is_connected:
            events.append(
                self._event(
                    "wifi_disconnected",
                    source_key,
                    entry.external_wifi_id,
                    title=entry.ssid,
                    description=entry.security_type,
                    evidence_id=entry.evidence_id,
                    timestamp=entry.last_connected,
                    discriminator="disconnect",
                )
            )
        elif changed:
            events.append(
                self._event(
                    "wifi_connected",
                    source_key,
                    entry.external_wifi_id,
                    title=entry.ssid,
                    description=entry.security_type,
                    evidence_id=entry.evidence_id,
                    timestamp=entry.last_connected,
                    discriminator=str(entry.last_connected),
                )
            )
        return events

    def _store_bluetooth(self, entry, scope: Dict[str, Any], stored: StoredSourceResult, source_key: str) -> List[SystemTimelineEvent]:
        """Emit ``bluetooth_paired``/``bluetooth_connected``/``bluetooth_disconnected``.

        Same ``is_connected`` transition approach as :meth:`_store_wifi`
        (the field only exists in ``metadata_json``, read from the
        pre-upsert row).
        """
        fields = entry.to_fields(**scope)
        previous = self.bluetooth_repository.find_existing(fields)
        previous_connected = bool(self._previous_metadata(previous).get("is_connected"))
        row, created, changed = self.bluetooth_repository.upsert_with_diff(
            fields, watch_fields=("last_connected", "device_address")
        )
        bonded = str(entry.metadata.get("bond_state", "")).upper() == "BONDED"
        is_connected = bool(entry.metadata.get("is_connected"))

        events: List[SystemTimelineEvent] = []
        if created:
            stored.new_bluetooth_devices += 1
            if bonded:
                events.append(
                    self._event(
                        "bluetooth_paired",
                        source_key,
                        entry.external_bluetooth_id,
                        title=entry.device_name or entry.device_address,
                        description=entry.device_address,
                        evidence_id=entry.evidence_id,
                        timestamp=entry.last_connected,
                    )
                )
            if is_connected:
                events.append(
                    self._event(
                        "bluetooth_connected",
                        source_key,
                        entry.external_bluetooth_id,
                        title=entry.device_name or entry.device_address,
                        description=entry.device_address,
                        evidence_id=entry.evidence_id,
                        timestamp=entry.last_connected,
                        discriminator="initial-connect",
                    )
                )
            return events

        if is_connected and not previous_connected:
            events.append(
                self._event(
                    "bluetooth_connected",
                    source_key,
                    entry.external_bluetooth_id,
                    title=entry.device_name or entry.device_address,
                    description=entry.device_address,
                    evidence_id=entry.evidence_id,
                    timestamp=entry.last_connected,
                    discriminator=str(entry.last_connected) or "connect",
                )
            )
        elif previous_connected and not is_connected:
            events.append(
                self._event(
                    "bluetooth_disconnected",
                    source_key,
                    entry.external_bluetooth_id,
                    title=entry.device_name or entry.device_address,
                    description=entry.device_address,
                    evidence_id=entry.evidence_id,
                    timestamp=entry.last_connected,
                    discriminator="disconnect",
                )
            )
        elif changed and bonded:
            events.append(
                self._event(
                    "bluetooth_paired",
                    source_key,
                    entry.external_bluetooth_id,
                    title=entry.device_name or entry.device_address,
                    description=entry.device_address,
                    evidence_id=entry.evidence_id,
                    timestamp=entry.last_connected,
                    discriminator=str(entry.last_connected),
                )
            )
        return events

    def _store_download(self, entry, scope: Dict[str, Any], stored: StoredSourceResult, source_key: str) -> List[SystemTimelineEvent]:
        """Emit ``download_detected``/``download_completed``/``download_interrupted``.

        ``completion_state`` (``"completed"``/``"interrupted"``, from
        :func:`~core.system.parsers.readers.download_completion_state`)
        only lives in ``metadata_json``, so -- like the Wi-Fi/Bluetooth
        connection state above -- the previous row is read before the
        upsert to detect a state transition (e.g. a ``.crdownload`` file
        being renamed to its final name once the download finishes).
        """
        fields = entry.to_fields(**scope)
        previous = self.download_repository.find_existing(fields)
        previous_state = self._previous_metadata(previous).get("completion_state")
        row, created, changed = self.download_repository.upsert_with_diff(
            fields, watch_fields=("modified_time", "file_size")
        )
        completion_state = entry.metadata.get("completion_state") or "completed"

        events: List[SystemTimelineEvent] = []
        if created:
            stored.new_downloads += 1
            events.append(
                self._event(
                    "download_detected",
                    source_key,
                    entry.external_download_id,
                    title=entry.file_name,
                    description=entry.source_url,
                    evidence_id=entry.evidence_id,
                    timestamp=entry.modified_time,
                )
            )
            events.append(
                self._event(
                    "download_interrupted" if completion_state == "interrupted" else "download_completed",
                    source_key,
                    entry.external_download_id,
                    title=entry.file_name,
                    description=entry.source_url,
                    evidence_id=entry.evidence_id,
                    timestamp=entry.modified_time,
                    discriminator=completion_state,
                )
            )
            return events

        if previous_state and previous_state != completion_state:
            events.append(
                self._event(
                    "download_interrupted" if completion_state == "interrupted" else "download_completed",
                    source_key,
                    entry.external_download_id,
                    title=entry.file_name,
                    description=entry.source_url,
                    evidence_id=entry.evidence_id,
                    timestamp=entry.modified_time,
                    discriminator=f"{previous_state}->{completion_state}:{entry.modified_time}",
                )
            )
        elif changed:
            events.append(
                self._event(
                    "download_detected",
                    source_key,
                    entry.external_download_id,
                    title=entry.file_name,
                    description=entry.source_url,
                    evidence_id=entry.evidence_id,
                    timestamp=entry.modified_time,
                    discriminator=str(entry.modified_time),
                )
            )
        return events

    @staticmethod
    def _event(
        event_type: str,
        source_key: str,
        external_id: str,
        *,
        title: Optional[str],
        description: Optional[str] = None,
        evidence_id: Optional[int] = None,
        timestamp: Optional[str] = None,
        discriminator: str = "",
    ) -> SystemTimelineEvent:
        return SystemTimelineEvent(
            external_event_id=f"{event_type}-{external_id}",
            event_type=event_type,
            title=title or event_type.replace("_", " ").title(),
            event_timestamp_utc=timestamp or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            dedup_key=_dedup_key(event_type, source_key, external_id, discriminator),
            description=description,
            evidence_id=evidence_id,
            metadata={"source_key": source_key},
        )
