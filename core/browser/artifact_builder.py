"""Persistence for browser profiles and normalized artifacts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

from core.browser.models import ParsedBrowserProfile
from core.browser.parser_base import ParsedBrowserData
from database.repositories.browser_artifact_repository import BrowserArtifactRepository
from database.repositories.browser_profile_repository import BrowserProfileRepository


@dataclass
class StoredProfileResult:
    profile: Dict[str, Any]
    new_history: int = 0
    new_downloads: int = 0
    new_bookmarks: int = 0
    new_search_terms: int = 0
    new_cookies: int = 0
    new_sessions: int = 0
    new_autofill: int = 0
    new_extensions: int = 0
    new_tabs: int = 0
    new_cache: int = 0
    new_favicons: int = 0
    new_unknown: int = 0
    new_domains: int = 0
    new_navigation: int = 0
    new_top_sites: int = 0
    new_permissions: int = 0
    new_storage: int = 0

    @property
    def new_artifacts(self) -> int:
        return (
            self.new_history
            + self.new_downloads
            + self.new_bookmarks
            + self.new_search_terms
            + self.new_cookies
            + self.new_sessions
            + self.new_autofill
            + self.new_extensions
            + self.new_tabs
            + self.new_cache
            + self.new_favicons
            + self.new_unknown
            + self.new_domains
            + self.new_navigation
            + self.new_top_sites
            + self.new_permissions
            + self.new_storage
        )


@dataclass
class StoredBrowserResult:
    profiles: List[StoredProfileResult] = field(default_factory=list)
    new_artifacts: int = 0


class BrowserArtifactBuilder:
    """Dependency-ordered storage for :class:`~core.browser.parser_base.ParsedBrowserData`."""

    def __init__(self, db_path=None) -> None:
        self.profile_repository = BrowserProfileRepository(db_path)
        self.artifact_repository = BrowserArtifactRepository(db_path)

    def upsert_profile(self, profile) -> Dict[str, Any]:
        existing = self.profile_repository.find_by_external_id(
            profile.case_number,
            profile.device_uid,
            profile.app_key,
            profile.external_profile_id,
        )
        if existing:
            updates = {
                key: value
                for key, value in profile.to_fields().items()
                if key not in ("case_number", "device_uid", "app_key", "external_profile_id", "created_at")
                and value is not None
            }
            if updates:
                return self.profile_repository.update(existing["profile_id"], updates) or existing
            return existing
        return self.profile_repository.insert(profile.to_fields())

    def store(self, parsed_data: ParsedBrowserData) -> StoredBrowserResult:
        result = StoredBrowserResult()
        for parsed_profile in parsed_data.profiles:
            stored = self._store_profile(parsed_profile)
            result.profiles.append(stored)
            result.new_artifacts += stored.new_artifacts
        return result

    def _store_profile(self, parsed: ParsedBrowserProfile) -> StoredProfileResult:
        profile_row = self.upsert_profile(parsed.profile)
        profile_id = profile_row["profile_id"]
        case_number = parsed.profile.case_number
        device_uid = parsed.profile.device_uid
        app_key = parsed.profile.app_key
        stored = StoredProfileResult(profile=profile_row)

        for entry in parsed.history:
            _, created = self.artifact_repository.upsert_history(
                entry.to_fields(case_number=case_number, device_uid=device_uid, app_key=app_key, profile_id=profile_id)
            )
            if created:
                stored.new_history += 1

        for entry in parsed.downloads:
            _, created = self.artifact_repository.upsert_download(
                entry.to_fields(case_number=case_number, device_uid=device_uid, app_key=app_key, profile_id=profile_id)
            )
            if created:
                stored.new_downloads += 1

        for entry in parsed.bookmarks:
            _, created = self.artifact_repository.upsert_bookmark(
                entry.to_fields(case_number=case_number, device_uid=device_uid, app_key=app_key, profile_id=profile_id)
            )
            if created:
                stored.new_bookmarks += 1

        for entry in parsed.search_terms:
            _, created = self.artifact_repository.upsert_search_term(
                entry.to_fields(case_number=case_number, device_uid=device_uid, app_key=app_key, profile_id=profile_id)
            )
            if created:
                stored.new_search_terms += 1

        for entry in parsed.cookies:
            _, created = self.artifact_repository.upsert_cookie(
                entry.to_fields(case_number=case_number, device_uid=device_uid, app_key=app_key, profile_id=profile_id)
            )
            if created:
                stored.new_cookies += 1

        for entry in parsed.sessions:
            _, created = self.artifact_repository.upsert_session(
                entry.to_fields(case_number=case_number, device_uid=device_uid, app_key=app_key, profile_id=profile_id)
            )
            if created:
                stored.new_sessions += 1

        for entry in parsed.autofill:
            _, created = self.artifact_repository.upsert_autofill(
                entry.to_fields(case_number=case_number, device_uid=device_uid, app_key=app_key, profile_id=profile_id)
            )
            if created:
                stored.new_autofill += 1

        for entry in parsed.extensions:
            _, created = self.artifact_repository.upsert_extension(
                entry.to_fields(case_number=case_number, device_uid=device_uid, app_key=app_key, profile_id=profile_id)
            )
            if created:
                stored.new_extensions += 1

        for entry in parsed.tabs:
            _, created = self.artifact_repository.upsert_tab(
                entry.to_fields(case_number=case_number, device_uid=device_uid, app_key=app_key, profile_id=profile_id)
            )
            if created:
                stored.new_tabs += 1

        for entry in parsed.cache_index:
            _, created = self.artifact_repository.upsert_cache(
                entry.to_fields(case_number=case_number, device_uid=device_uid, app_key=app_key, profile_id=profile_id)
            )
            if created:
                stored.new_cache += 1

        for entry in parsed.favicons:
            _, created = self.artifact_repository.upsert_favicon(
                entry.to_fields(case_number=case_number, device_uid=device_uid, app_key=app_key, profile_id=profile_id)
            )
            if created:
                stored.new_favicons += 1

        for entry in parsed.unknown_artifacts:
            _, created = self.artifact_repository.upsert_unknown(
                entry.to_fields(case_number=case_number, device_uid=device_uid, app_key=app_key, profile_id=profile_id)
            )
            if created:
                stored.new_unknown += 1

        for entry in parsed.domains:
            _, created = self.artifact_repository.upsert_domain(
                entry.to_fields(case_number=case_number, device_uid=device_uid, app_key=app_key, profile_id=profile_id)
            )
            if created:
                stored.new_domains += 1

        for entry in parsed.navigation:
            _, created = self.artifact_repository.upsert_navigation(
                entry.to_fields(case_number=case_number, device_uid=device_uid, app_key=app_key, profile_id=profile_id)
            )
            if created:
                stored.new_navigation += 1

        for entry in parsed.top_sites:
            _, created = self.artifact_repository.upsert_top_site(
                entry.to_fields(case_number=case_number, device_uid=device_uid, app_key=app_key, profile_id=profile_id)
            )
            if created:
                stored.new_top_sites += 1

        for entry in parsed.permissions:
            _, created = self.artifact_repository.upsert_permission(
                entry.to_fields(case_number=case_number, device_uid=device_uid, app_key=app_key, profile_id=profile_id)
            )
            if created:
                stored.new_permissions += 1

        for entry in parsed.storage_metadata:
            _, created = self.artifact_repository.upsert_storage(
                entry.to_fields(case_number=case_number, device_uid=device_uid, app_key=app_key, profile_id=profile_id)
            )
            if created:
                stored.new_storage += 1

        return stored
