"""Android system artifact parser (Phase 7.3.2/7.3.3).

Discovers the raw ``dumpsys``/``getprop``/``df`` dumps written by
:class:`~core.acquisition.system_artifacts_collector.SystemArtifactsCollector`
plus the already-acquired Downloads/Documents/Media evidence folders, and
turns them into framework-native :mod:`core.system.models` instances. Every
artifact produced here shares one :class:`~core.system.models.SystemSource`
identity (``android-system-<device_uid>``) so a single "Android Device"
system source accumulates applications, storage, Wi-Fi, Bluetooth, SIM,
accounts, downloads, documents, and media regardless of which raw dump
produced them.

No credentials, authentication tokens, or root-only artifacts are parsed
here -- every raw input is something a plain (non-root) ``adb shell``
session or an already-acquired file can lawfully provide.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from core.system.models import (
    AccountInfo,
    ApplicationPermission,
    BluetoothDevice,
    DeviceInfo,
    DownloadArtifact,
    InstalledApplication,
    MediaArtifact,
    ParsedSystemSource,
    RecentDocument,
    SimInfo,
    StorageVolume,
    SystemSource,
    WifiNetwork,
)
from core.system.parser_base import ParsedSystemData, ParserContext, ParserSource, SystemParser
from core.system.parsers import readers
from database.repositories.evidence_repository import EvidenceRepository

_MEDIA_KIND_BY_FOLDER = {"images": "image", "videos": "video", "audio": "audio"}


class AndroidSystemParser(SystemParser):
    """Parses Android system metadata acquired via ``SystemArtifactsCollector``."""

    source_key = "android_system"
    display_name = "Android System Artifacts"
    platform = "android"

    def __init__(self, evidence_repository: Optional[EvidenceRepository] = None) -> None:
        # Read-only evidence lookups only (never SQL, never a write path)
        # so Downloads/Documents/Media entries can carry a real
        # ``evidence_id`` back to the row the acquisition pipeline already
        # hashed and registered -- optional dependency injection keeps this
        # parser testable without a real database.
        self._evidence_repository = evidence_repository

    def _evidence_repo(self) -> Optional[EvidenceRepository]:
        if self._evidence_repository is None:
            try:
                self._evidence_repository = EvidenceRepository()
            except Exception:
                return None
        return self._evidence_repository

    # -- discovery ----------------------------------------------------------

    def discover(self, context: ParserContext) -> List[ParserSource]:
        evidence_root = Path(context.evidence_root)
        metadata_dir = evidence_root / "system_metadata"
        sources: List[ParserSource] = []

        raw_dump_kinds = {
            "packages.txt": ["packages"],
            "storage.txt": ["storage"],
            "properties.txt": ["device_profile", "sim"],
            "wifi.txt": ["wifi"],
            "bluetooth.txt": ["bluetooth"],
            "accounts.txt": ["accounts"],
        }
        for filename, kinds in raw_dump_kinds.items():
            candidate = metadata_dir / filename
            if not candidate.exists():
                continue
            for kind in kinds:
                sources.append(ParserSource(path=str(candidate), description=f"Android {kind} dump", metadata={"kind": kind}))

        downloads_dir = evidence_root / "downloads"
        if downloads_dir.exists():
            sources.append(ParserSource(path=str(downloads_dir), description="Android downloads", metadata={"kind": "downloads"}))

        documents_dir = evidence_root / "documents"
        if documents_dir.exists():
            sources.append(ParserSource(path=str(documents_dir), description="Android documents", metadata={"kind": "documents"}))

        if any((evidence_root / folder).exists() for folder in _MEDIA_KIND_BY_FOLDER):
            sources.append(ParserSource(path=str(evidence_root), description="Android media", metadata={"kind": "media"}))

        inventory_path = evidence_root / "applications" / "applications_inventory.json"
        if inventory_path.exists():
            sources.append(
                ParserSource(
                    path=str(inventory_path),
                    description="Application inventory",
                    metadata={"kind": "applications_inventory"},
                )
            )

        return sources

    def validate(self, context: ParserContext, source: ParserSource) -> bool:
        return Path(source.path).exists()

    # -- parsing --------------------------------------------------------------

    def parse(self, context: ParserContext, source: ParserSource) -> ParsedSystemData:
        kind = source.metadata.get("kind")
        handler = {
            "packages": self._parse_packages,
            "storage": self._parse_storage,
            "device_profile": self._parse_device_profile,
            "sim": self._parse_sim,
            "wifi": self._parse_wifi,
            "bluetooth": self._parse_bluetooth,
            "accounts": self._parse_accounts,
            "downloads": self._parse_downloads,
            "documents": self._parse_documents,
            "media": self._parse_media,
            "applications_inventory": self._parse_applications_inventory,
        }.get(kind)
        if handler is None:
            return ParsedSystemData(warnings=[f"Unknown Android system source kind: {kind!r}"])
        return handler(context, source)

    def _base_source(self, context: ParserContext) -> SystemSource:
        return SystemSource(
            case_number=context.case_number,
            device_uid=context.device_uid,
            source_key=self.source_key,
            external_source_id=f"android-system-{context.device_uid}",
            source_name="Android Device System Artifacts",
            source_path=context.evidence_root,
        )

    def _evidence_id_for(self, context: ParserContext, path: Path) -> Optional[int]:
        repository = self._evidence_repo()
        if repository is None:
            return None
        relative_path = readers.relative_to_device_root(context.evidence_root, path)
        if relative_path is None:
            return None
        try:
            row = repository.find_by_case_and_path(context.case_number, context.device_uid, relative_path)
        except Exception:
            return None
        return row["id"] if row else None

    def _read_text(self, path: str) -> str:
        return Path(path).read_text(encoding="utf-8", errors="replace")

    # -- Phase 7.3.2: Applications, Device Info, Storage ---------------------

    def _parse_packages(self, context: ParserContext, source: ParserSource) -> ParsedSystemData:
        text = self._read_text(source.path)
        raw_apps, raw_permissions = readers.parse_dumpsys_packages(text)
        parsed_source = ParsedSystemSource(source=self._base_source(context))
        warnings: List[str] = []

        for raw in raw_apps:
            try:
                parsed_source.applications.append(
                    InstalledApplication(
                        external_application_id=raw["package_name"],
                        package_name=raw["package_name"],
                        app_label=raw.get("app_label"),
                        version_name=raw.get("version_name"),
                        install_time=raw.get("install_time"),
                        update_time=raw.get("update_time"),
                    )
                )
            except Exception as exc:
                warnings.append(f"Failed to parse application {raw.get('package_name')}: {exc}")

        for raw in raw_permissions:
            try:
                parsed_source.permissions.append(
                    ApplicationPermission(
                        external_permission_id=f"{raw['package_name']}:{raw['permission_name']}",
                        package_name=raw["package_name"],
                        permission_name=raw["permission_name"],
                        granted_flag=raw.get("granted_flag", 1),
                    )
                )
            except Exception as exc:
                warnings.append(f"Failed to parse permission row: {exc}")

        return ParsedSystemData(sources=[parsed_source], warnings=warnings)

    def _parse_applications_inventory(self, context: ParserContext, source: ParserSource) -> ParsedSystemData:
        import json

        payload = json.loads(self._read_text(source.path))
        parsed_source = ParsedSystemSource(source=self._base_source(context))
        warnings: List[str] = []

        for raw in payload.get("applications", []):
            try:
                parsed_source.applications.append(
                    InstalledApplication(
                        external_application_id=raw["package_name"],
                        package_name=raw["package_name"],
                        app_label=raw.get("app_label"),
                        version_name=raw.get("version_name"),
                        removed_flag=1 if raw.get("removed") else 0,
                        metadata={
                            "category": raw.get("category"),
                            "hidden": raw.get("hidden"),
                            "disabled": raw.get("disabled"),
                            "system_app": raw.get("system_app"),
                            "launcher_visible": raw.get("launcher_visible"),
                            "apk_acquired": raw.get("apk_acquired"),
                            "local_apk_path": raw.get("local_apk_path"),
                            "apk_path": raw.get("apk_path"),
                        },
                    )
                )
            except Exception as exc:
                warnings.append(f"Failed to parse inventory row {raw.get('package_name')}: {exc}")

        return ParsedSystemData(sources=[parsed_source], warnings=warnings)

    def _parse_storage(self, context: ParserContext, source: ParserSource) -> ParsedSystemData:
        text = self._read_text(source.path)
        parsed_source = ParsedSystemSource(source=self._base_source(context))
        for raw in readers.parse_df_output(text):
            parsed_source.storage_volumes.append(
                StorageVolume(
                    external_storage_id=raw["mount_path"],
                    volume_label=raw.get("volume_label"),
                    mount_path=raw.get("mount_path"),
                    total_bytes=raw.get("total_bytes"),
                    free_bytes=raw.get("free_bytes"),
                )
            )
        return ParsedSystemData(sources=[parsed_source])

    def _parse_device_profile(self, context: ParserContext, source: ParserSource) -> ParsedSystemData:
        text = self._read_text(source.path)
        properties = readers.parse_getprop(text)
        parsed_source = ParsedSystemSource(source=self._base_source(context))
        for raw in readers.device_info_from_properties(properties):
            parsed_source.device_info.append(
                DeviceInfo(
                    external_device_info_id=raw["info_key"],
                    info_key=raw["info_key"],
                    info_value=raw.get("info_value"),
                )
            )
        return ParsedSystemData(sources=[parsed_source])

    # -- Phase 7.3.3: Wi-Fi, Bluetooth, SIM, Accounts ------------------------

    def _parse_sim(self, context: ParserContext, source: ParserSource) -> ParsedSystemData:
        text = self._read_text(source.path)
        properties = readers.parse_getprop(text)
        parsed_source = ParsedSystemSource(source=self._base_source(context))
        for raw in readers.parse_sim_properties(properties):
            parsed_source.sim_info.append(
                SimInfo(
                    external_sim_id=raw["external_sim_id"],
                    carrier_name=raw.get("carrier_name"),
                    sim_serial=raw.get("sim_serial"),
                    phone_number=raw.get("phone_number"),
                    sim_state=raw.get("sim_state"),
                    metadata={
                        "country": raw.get("country"),
                        "mcc": raw.get("mcc"),
                        "mnc": raw.get("mnc"),
                        "slot": raw.get("slot"),
                        "iccid": raw.get("iccid"),
                        "imsi": raw.get("imsi"),
                        "roaming_state": raw.get("roaming_state"),
                        "active_state": raw.get("active_state"),
                    },
                )
            )
        return ParsedSystemData(sources=[parsed_source])

    def _parse_wifi(self, context: ParserContext, source: ParserSource) -> ParsedSystemData:
        text = self._read_text(source.path)
        parsed_source = ParsedSystemSource(source=self._base_source(context))
        for raw in readers.parse_wifi_dumpsys(text):
            parsed_source.wifi_networks.append(
                WifiNetwork(
                    external_wifi_id=raw["external_wifi_id"],
                    ssid=raw["ssid"],
                    security_type=raw.get("security_type"),
                    last_connected=raw.get("last_connected"),
                    metadata={
                        "bssid": raw.get("bssid"),
                        "hidden": raw.get("hidden"),
                        "frequency_mhz": raw.get("frequency_mhz"),
                        "signal_level_dbm": raw.get("signal_level_dbm"),
                        "priority": raw.get("priority"),
                        "configured": raw.get("configured"),
                        "is_connected": raw.get("is_connected"),
                        "ip_address": raw.get("ip_address"),
                        "gateway": raw.get("gateway"),
                        "dns_servers": raw.get("dns_servers"),
                        "mac_address": raw.get("mac_address"),
                        "ip_assignment": raw.get("ip_assignment"),
                    },
                )
            )
        return ParsedSystemData(sources=[parsed_source])

    def _parse_bluetooth(self, context: ParserContext, source: ParserSource) -> ParsedSystemData:
        text = self._read_text(source.path)
        parsed_source = ParsedSystemSource(source=self._base_source(context))
        for raw in readers.parse_bluetooth_dumpsys(text):
            parsed_source.bluetooth_devices.append(
                BluetoothDevice(
                    external_bluetooth_id=raw["external_bluetooth_id"],
                    device_name=raw.get("device_name"),
                    device_address=raw.get("device_address"),
                    last_connected=raw.get("last_connected"),
                    metadata={
                        "bond_state": raw.get("bond_state"),
                        "device_class": raw.get("device_class"),
                        "manufacturer": raw.get("manufacturer"),
                        "is_connected": raw.get("is_connected"),
                        "first_paired": raw.get("first_paired"),
                        "connection_history": raw.get("connection_history") or [],
                    },
                )
            )
        return ParsedSystemData(sources=[parsed_source])

    def _parse_accounts(self, context: ParserContext, source: ParserSource) -> ParsedSystemData:
        text = self._read_text(source.path)
        parsed_source = ParsedSystemSource(source=self._base_source(context))
        for raw in readers.parse_accounts_dumpsys(text):
            parsed_source.accounts.append(
                AccountInfo(
                    external_account_id=raw["external_account_id"],
                    account_type=raw.get("account_type"),
                    account_name=raw.get("account_name"),
                    sync_enabled=raw.get("sync_enabled"),
                    metadata={"provider": raw.get("provider")},
                )
            )
        return ParsedSystemData(sources=[parsed_source])

    # -- Phase 7.3.3: Downloads, Recent Documents, Media ---------------------

    def _parse_downloads(self, context: ParserContext, source: ParserSource) -> ParsedSystemData:
        parsed_source = ParsedSystemSource(source=self._base_source(context))
        for path in readers.iter_local_files(Path(source.path)):
            meta = readers.file_metadata(path)
            parsed_source.downloads.append(
                DownloadArtifact(
                    external_download_id=meta["file_path"],
                    file_name=meta["file_name"],
                    file_path=meta["file_path"],
                    file_size=meta["file_size"],
                    modified_time=meta["modified_time"],
                    evidence_id=self._evidence_id_for(context, path),
                    metadata={
                        "mime_type": readers.guess_mime_type(meta["file_name"]),
                        "completion_state": readers.download_completion_state(meta["file_name"]),
                    },
                )
            )
        return ParsedSystemData(sources=[parsed_source])

    def _parse_documents(self, context: ParserContext, source: ParserSource) -> ParsedSystemData:
        parsed_source = ParsedSystemSource(source=self._base_source(context))
        for path in readers.iter_local_files(Path(source.path)):
            meta = readers.file_metadata(path)
            parsed_source.documents.append(
                RecentDocument(
                    external_document_id=meta["file_path"],
                    file_name=meta["file_name"],
                    file_path=meta["file_path"],
                    file_size=meta["file_size"],
                    created_time=meta["created_time"],
                    modified_time=meta["modified_time"],
                    evidence_id=self._evidence_id_for(context, path),
                    metadata={"extension": meta["extension"], "mime_type": readers.guess_mime_type(meta["file_name"])},
                )
            )
        return ParsedSystemData(sources=[parsed_source])

    def _parse_media(self, context: ParserContext, source: ParserSource) -> ParsedSystemData:
        evidence_root = Path(source.path)
        parsed_source = ParsedSystemSource(source=self._base_source(context))
        for folder_name, media_type in _MEDIA_KIND_BY_FOLDER.items():
            folder = evidence_root / folder_name
            for path in readers.iter_local_files(folder):
                meta = readers.file_metadata(path)
                technical_metadata = readers.media_technical_metadata(path, media_type)
                parsed_source.media.append(
                    MediaArtifact(
                        external_media_id=meta["file_path"],
                        file_name=meta["file_name"],
                        file_path=meta["file_path"],
                        media_type=media_type,
                        file_size=meta["file_size"],
                        created_time=meta["created_time"],
                        modified_time=meta["modified_time"],
                        evidence_id=self._evidence_id_for(context, path),
                        metadata=technical_metadata,
                    )
                )
        return ParsedSystemData(sources=[parsed_source])
