"""Framework-native browser artifact dataclasses."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class BrowserProfile:
    case_number: str
    device_uid: str
    app_key: str
    external_profile_id: str
    profile_name: Optional[str] = None
    profile_path: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self) -> Dict[str, Any]:
        return {
            "case_number": self.case_number,
            "device_uid": self.device_uid,
            "app_key": self.app_key,
            "external_profile_id": self.external_profile_id,
            "profile_name": self.profile_name,
            "profile_path": self.profile_path,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class HistoryEntry:
    external_history_id: str
    url: str
    title: Optional[str] = None
    visit_count: int = 0
    typed_count: int = 0
    last_visit_time: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, app_key: str, profile_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "app_key": app_key,
            "profile_id": profile_id,
            "external_history_id": self.external_history_id,
            "url": self.url,
            "title": self.title,
            "visit_count": self.visit_count,
            "typed_count": self.typed_count,
            "last_visit_time": self.last_visit_time,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class DownloadEntry:
    external_download_id: str
    url: Optional[str] = None
    target_path: Optional[str] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    received_bytes: Optional[int] = None
    total_bytes: Optional[int] = None
    state: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, app_key: str, profile_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "app_key": app_key,
            "profile_id": profile_id,
            "external_download_id": self.external_download_id,
            "url": self.url,
            "target_path": self.target_path,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "received_bytes": self.received_bytes,
            "total_bytes": self.total_bytes,
            "state": self.state,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class BookmarkEntry:
    external_bookmark_id: str
    url: Optional[str] = None
    title: Optional[str] = None
    folder: Optional[str] = None
    date_added: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, app_key: str, profile_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "app_key": app_key,
            "profile_id": profile_id,
            "external_bookmark_id": self.external_bookmark_id,
            "url": self.url,
            "title": self.title,
            "folder": self.folder,
            "date_added": self.date_added,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class SearchTermEntry:
    external_search_id: str
    search_term: str
    url: Optional[str] = None
    search_time: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, app_key: str, profile_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "app_key": app_key,
            "profile_id": profile_id,
            "external_search_id": self.external_search_id,
            "search_term": self.search_term,
            "url": self.url,
            "search_time": self.search_time,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class CookieMetadata:
    external_cookie_id: str
    host: Optional[str] = None
    name: Optional[str] = None
    path: Optional[str] = None
    created_time: Optional[str] = None
    expires_time: Optional[str] = None
    secure: bool = False
    http_only: bool = False
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, app_key: str, profile_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "app_key": app_key,
            "profile_id": profile_id,
            "external_cookie_id": self.external_cookie_id,
            "host": self.host,
            "name": self.name,
            "path": self.path,
            "created_time": self.created_time,
            "expires_time": self.expires_time,
            "secure_flag": int(self.secure),
            "http_only_flag": int(self.http_only),
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class SessionMetadata:
    external_session_id: str
    session_type: Optional[str] = None
    started_time: Optional[str] = None
    ended_time: Optional[str] = None
    tab_count: int = 0
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, app_key: str, profile_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "app_key": app_key,
            "profile_id": profile_id,
            "external_session_id": self.external_session_id,
            "session_type": self.session_type,
            "started_time": self.started_time,
            "ended_time": self.ended_time,
            "tab_count": self.tab_count,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class AutofillMetadata:
    external_autofill_id: str
    field_name: Optional[str] = None
    created_time: Optional[str] = None
    last_used_time: Optional[str] = None
    use_count: int = 0
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, app_key: str, profile_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "app_key": app_key,
            "profile_id": profile_id,
            "external_autofill_id": self.external_autofill_id,
            "field_name": self.field_name,
            "created_time": self.created_time,
            "last_used_time": self.last_used_time,
            "use_count": self.use_count,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class ExtensionMetadata:
    external_extension_id: str
    name: Optional[str] = None
    version: Optional[str] = None
    enabled: bool = True
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, app_key: str, profile_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "app_key": app_key,
            "profile_id": profile_id,
            "external_extension_id": self.external_extension_id,
            "name": self.name,
            "version": self.version,
            "enabled_flag": int(self.enabled),
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class TabEntry:
    external_tab_id: str
    url: Optional[str] = None
    title: Optional[str] = None
    last_accessed: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, app_key: str, profile_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "app_key": app_key,
            "profile_id": profile_id,
            "external_tab_id": self.external_tab_id,
            "url": self.url,
            "title": self.title,
            "last_accessed": self.last_accessed,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class CacheIndexEntry:
    external_cache_id: str
    url: Optional[str] = None
    cache_key: Optional[str] = None
    last_updated: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, app_key: str, profile_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "app_key": app_key,
            "profile_id": profile_id,
            "external_cache_id": self.external_cache_id,
            "url": self.url,
            "cache_key": self.cache_key,
            "last_updated": self.last_updated,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class FaviconEntry:
    external_favicon_id: str
    url: Optional[str] = None
    icon_url: Optional[str] = None
    last_updated: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, app_key: str, profile_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "app_key": app_key,
            "profile_id": profile_id,
            "external_favicon_id": self.external_favicon_id,
            "url": self.url,
            "icon_url": self.icon_url,
            "last_updated": self.last_updated,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class UnknownArtifact:
    external_artifact_id: str
    artifact_type: str = "unknown"
    description: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, app_key: str, profile_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "app_key": app_key,
            "profile_id": profile_id,
            "external_artifact_id": self.external_artifact_id,
            "artifact_type": self.artifact_type,
            "description": self.description,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class DomainEntry:
    external_domain_id: str
    domain: str
    visit_count: int = 0
    typed_count: int = 0
    last_visit_time: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, app_key: str, profile_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "app_key": app_key,
            "profile_id": profile_id,
            "external_domain_id": self.external_domain_id,
            "domain": self.domain,
            "visit_count": self.visit_count,
            "typed_count": self.typed_count,
            "last_visit_time": self.last_visit_time,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class NavigationEntry:
    external_navigation_id: str
    url: str
    title: Optional[str] = None
    visit_time: Optional[str] = None
    transition: Optional[str] = None
    from_visit_id: Optional[int] = None
    redirect_chain: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, app_key: str, profile_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "app_key": app_key,
            "profile_id": profile_id,
            "external_navigation_id": self.external_navigation_id,
            "url": self.url,
            "title": self.title,
            "visit_time": self.visit_time,
            "transition": self.transition,
            "from_visit_id": self.from_visit_id,
            "redirect_chain": self.redirect_chain,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class TopSiteEntry:
    external_top_site_id: str
    url: str
    title: Optional[str] = None
    url_rank: Optional[int] = None
    last_updated: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, app_key: str, profile_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "app_key": app_key,
            "profile_id": profile_id,
            "external_top_site_id": self.external_top_site_id,
            "url": self.url,
            "title": self.title,
            "url_rank": self.url_rank,
            "last_updated": self.last_updated,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class PermissionMetadata:
    external_permission_id: str
    permission_type: str
    origin: Optional[str] = None
    setting: Optional[str] = None
    last_updated: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, app_key: str, profile_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "app_key": app_key,
            "profile_id": profile_id,
            "external_permission_id": self.external_permission_id,
            "permission_type": self.permission_type,
            "origin": self.origin,
            "setting": self.setting,
            "last_updated": self.last_updated,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class StorageMetadata:
    external_storage_id: str
    storage_type: str
    origin: Optional[str] = None
    name: Optional[str] = None
    last_updated: Optional[str] = None
    evidence_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self, *, case_number: str, device_uid: str, app_key: str, profile_id: int) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "app_key": app_key,
            "profile_id": profile_id,
            "external_storage_id": self.external_storage_id,
            "storage_type": self.storage_type,
            "origin": self.origin,
            "name": self.name,
            "last_updated": self.last_updated,
            "evidence_id": self.evidence_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
            "created_at": _now(),
        }


@dataclass
class ParsedBrowserProfile:
    profile: BrowserProfile
    history: List[HistoryEntry] = field(default_factory=list)
    downloads: List[DownloadEntry] = field(default_factory=list)
    bookmarks: List[BookmarkEntry] = field(default_factory=list)
    search_terms: List[SearchTermEntry] = field(default_factory=list)
    cookies: List[CookieMetadata] = field(default_factory=list)
    sessions: List[SessionMetadata] = field(default_factory=list)
    autofill: List[AutofillMetadata] = field(default_factory=list)
    extensions: List[ExtensionMetadata] = field(default_factory=list)
    tabs: List[TabEntry] = field(default_factory=list)
    cache_index: List[CacheIndexEntry] = field(default_factory=list)
    favicons: List[FaviconEntry] = field(default_factory=list)
    unknown_artifacts: List[UnknownArtifact] = field(default_factory=list)
    domains: List[DomainEntry] = field(default_factory=list)
    navigation: List[NavigationEntry] = field(default_factory=list)
    top_sites: List[TopSiteEntry] = field(default_factory=list)
    permissions: List[PermissionMetadata] = field(default_factory=list)
    storage_metadata: List[StorageMetadata] = field(default_factory=list)
