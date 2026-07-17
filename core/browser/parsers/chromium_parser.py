"""Chromium-based browser parser integrated with the Browser Framework."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Set

from core.browser.chromium_config import CHROMIUM_DATABASE_FILENAMES, BrowserPackageConfig
from core.browser.errors import ParserValidationResult
from core.browser.models import (
    AutofillMetadata,
    BookmarkEntry,
    BrowserProfile,
    CacheIndexEntry,
    CookieMetadata,
    DownloadEntry,
    ExtensionMetadata,
    FaviconEntry,
    HistoryEntry,
    ParsedBrowserProfile,
    SearchTermEntry,
    SessionMetadata,
    TabEntry,
)
from core.browser.parser_base import BrowserParser, ParsedBrowserData, ParsedTimelineEvent, ParserContext, ParserSource
from core.browser.parsers.chromium_advanced import (
    bookmark_timeline_events,
    download_state_and_events,
    enrich_history_advanced,
    extension_timeline_events,
    parse_preferences_source,
    parse_top_sites_source,
)
from core.browser.parsers.chromium_db_reader import (
    ChromiumDatabaseReader,
    normalize_timestamp,
    validate_chromium_database,
    validate_preferences_file,
    validate_top_sites_database,
)
from core.browser.parsers.chromium_schema import DOWNLOAD_STATE_COMPLETED, DOWNLOAD_STATE_IN_PROGRESS
from core.browser.url_utils import extract_domain


def _match_chromium_db_name(name: str, stem: str, known_names: Set[str]) -> Optional[str]:
    if name in known_names or stem in known_names:
        return name if name in known_names else stem
    for known in known_names:
        if name == known or stem == known:
            return known
        if name.endswith(f"_{known}") or stem.endswith(f"_{known}"):
            return known
        if known in name and known not in ("Web Data",):
            return known
    return None


class ChromiumBrowserParser(BrowserParser):
    """Shared parser for Chromium-family browsers."""

    package_config: BrowserPackageConfig | None = None

    def discover(self, context: ParserContext) -> List[ParserSource]:
        evidence_root = Path(context.evidence_root)
        sources: List[ParserSource] = []
        seen: Set[str] = set()
        if self.package_config is None:
            return sources
        search_roots = (
            evidence_root / f"{self.app_key}_databases",
            evidence_root / "browser_artifacts",
            evidence_root,
        )
        known_names = set(CHROMIUM_DATABASE_FILENAMES)
        for root in search_roots:
            if not root.exists():
                continue
            for pattern in ("*.db", "*.sqlite", "*.sqlite3"):
                for candidate in root.rglob(pattern):
                    if not candidate.is_file() or candidate.name.endswith(("-wal", "-shm")):
                        continue
                    matched_name = _match_chromium_db_name(candidate.name, candidate.stem, known_names)
                    if matched_name is None:
                        continue
                    resolved = str(candidate.resolve())
                    if resolved in seen:
                        continue
                    sources.append(
                        ParserSource(
                            path=resolved,
                            description=f"{self.display_name} database ({candidate.name})",
                            metadata={"package": self.package_config.package_name, "filename": matched_name},
                        )
                    )
                    seen.add(resolved)
            for candidate in root.rglob("*"):
                if not candidate.is_file() or candidate.name.endswith(("-wal", "-shm")):
                    continue
                matched_name = _match_chromium_db_name(candidate.name, candidate.stem, known_names)
                if matched_name is None:
                    continue
                resolved = str(candidate.resolve())
                if resolved in seen:
                    continue
                sources.append(
                    ParserSource(
                        path=resolved,
                        description=f"{self.display_name} database ({candidate.name})",
                        metadata={"package": self.package_config.package_name, "filename": matched_name},
                    )
                )
                seen.add(resolved)
        return sources

    def validate(self, context: ParserContext, source: ParserSource) -> bool:
        return self.validate_source(context, source).is_valid

    def validate_source(self, context: ParserContext, source: ParserSource) -> ParserValidationResult:
        filename = source.metadata.get("filename", "")
        if filename == "Login Data":
            return ParserValidationResult.fail("Login Data is acquired only; password decryption is not supported")
        if filename == "Top Sites":
            return validate_top_sites_database(source.path)
        if filename == "Preferences":
            return validate_preferences_file(source.path)
        if filename in ("History", "history.db") or filename not in ("Cookies", "Web Data", "Bookmarks", "Favicons"):
            return validate_chromium_database(source.path)
        return ParserValidationResult.fail(f"Artifact '{filename}' is acquired only in this phase")

    def parse(self, context: ParserContext, source: ParserSource) -> ParsedBrowserData:
        validation = self.validate_source(context, source)
        if not validation.is_valid:
            return ParsedBrowserData(warnings=validation.errors)
        filename = source.metadata.get("filename", "")
        if filename == "Top Sites":
            return self._parse_top_sites(context, source, validation)
        if filename == "Preferences":
            return self._parse_preferences(context, source, validation)
        return self._parse_history_database(context, source, validation)

    def _parse_top_sites(self, context: ParserContext, source: ParserSource, validation: ParserValidationResult) -> ParsedBrowserData:
        parsed = ParsedBrowserData(warnings=list(validation.warnings))
        profile = BrowserProfile(
            case_number=context.case_number,
            device_uid=context.device_uid,
            app_key=self.app_key,
            external_profile_id=f"{self.app_key}-top-sites",
            profile_name="Top Sites",
            profile_path=source.path,
            evidence_id=source.evidence_id,
        )
        parsed_profile = ParsedBrowserProfile(profile=profile)
        parsed_profile.top_sites = parse_top_sites_source(
            source.path, app_key=self.app_key, evidence_id=source.evidence_id, warnings=parsed.warnings
        )
        parsed.profiles.append(parsed_profile)
        return parsed

    def _parse_preferences(self, context: ParserContext, source: ParserSource, validation: ParserValidationResult) -> ParsedBrowserData:
        parsed = ParsedBrowserData(warnings=list(validation.warnings))
        profile = BrowserProfile(
            case_number=context.case_number,
            device_uid=context.device_uid,
            app_key=self.app_key,
            external_profile_id=f"{self.app_key}-preferences",
            profile_name="Preferences",
            profile_path=source.path,
            evidence_id=source.evidence_id,
        )
        parsed_profile = ParsedBrowserProfile(profile=profile)
        permissions, storage, profile_meta, events = parse_preferences_source(
            source.path, app_key=self.app_key, evidence_id=source.evidence_id, warnings=parsed.warnings
        )
        parsed_profile.permissions = permissions
        parsed_profile.storage_metadata = storage
        profile.metadata.update(profile_meta)
        parsed.timeline_events.extend(events)
        parsed.profiles.append(parsed_profile)
        return parsed

    def _parse_history_database(self, context: ParserContext, source: ParserSource, validation: ParserValidationResult) -> ParsedBrowserData:
        parsed = ParsedBrowserData(warnings=list(validation.warnings))
        profile_name = source.metadata.get("filename", "Default")
        profile = BrowserProfile(
            case_number=context.case_number,
            device_uid=context.device_uid,
            app_key=self.app_key,
            external_profile_id=f"{self.app_key}-{profile_name}",
            profile_name=profile_name,
            profile_path=source.path,
            evidence_id=source.evidence_id,
            metadata={"package": source.metadata.get("package"), "source_file": profile_name},
        )
        parsed_profile = ParsedBrowserProfile(profile=profile)
        timeline_events: List[ParsedTimelineEvent] = []

        with ChromiumDatabaseReader(source.path) as reader:
            parsed.warnings.extend(reader.warnings)
            for row in reader.iter_history():
                try:
                    external_id = f"{self.app_key}-hist-{row.url_id}"
                    last_visit = normalize_timestamp(row.last_visit_time)
                    parsed_profile.history.append(
                        HistoryEntry(
                            external_history_id=external_id,
                            url=row.url,
                            title=row.title,
                            visit_count=row.visit_count,
                            typed_count=row.typed_count,
                            last_visit_time=last_visit,
                            evidence_id=source.evidence_id,
                            metadata={"domain": extract_domain(row.url), "typed_url": row.typed_count > 0},
                        )
                    )
                    timeline_events.append(
                        ParsedTimelineEvent(
                            event_type="url_visited",
                            title="URL Visited",
                            description=(row.title or row.url)[:120],
                            event_timestamp_utc=last_visit,
                            dedup_key=f"browser:{self.app_key}:url_visited:{external_id}",
                            evidence_id=source.evidence_id,
                            metadata={"app_key": self.app_key, "url": row.url},
                        )
                    )
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse history row {row.url_id}: {exc}")

            for row in reader.iter_downloads():
                try:
                    external_id = f"{self.app_key}-dl-{row.download_id}"
                    start_time = normalize_timestamp(row.start_time)
                    state, dl_events = download_state_and_events(
                        row,
                        app_key=self.app_key,
                        external_id=external_id,
                        start_time=start_time,
                        evidence_id=source.evidence_id,
                    )
                    timeline_events.extend(dl_events)
                    parsed_profile.downloads.append(
                        DownloadEntry(
                            external_download_id=external_id,
                            url=row.url,
                            target_path=row.target_path,
                            start_time=start_time,
                            end_time=start_time if state == "completed" else None,
                            received_bytes=row.received_bytes,
                            total_bytes=row.total_bytes,
                            state=state,
                            evidence_id=source.evidence_id,
                            metadata={"source_url": row.url},
                        )
                    )
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse download row {row.download_id}: {exc}")

            for row in reader.iter_bookmarks():
                try:
                    external_id = f"{self.app_key}-bm-{row['_id']}"
                    date_added = normalize_timestamp(int(row["date_added"])) if row.get("date_added") else None
                    parsed_profile.bookmarks.append(
                        BookmarkEntry(
                            external_bookmark_id=external_id,
                            url=row.get("url"),
                            title=row.get("title"),
                            folder=row.get("folder"),
                            date_added=date_added,
                            evidence_id=source.evidence_id,
                            metadata={
                                "parent_id": row.get("parent_id"),
                                "folder_hierarchy": row.get("folder"),
                                "modified": bool(row.get("modified")),
                                "deleted": bool(row.get("deleted")),
                            },
                        )
                    )
                    timeline_events.extend(
                        bookmark_timeline_events(
                            row,
                            app_key=self.app_key,
                            external_id=external_id,
                            date_added=date_added,
                            evidence_id=source.evidence_id,
                        )
                    )
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse bookmark row: {exc}")

            for row in reader.iter_search_terms():
                try:
                    external_id = f"{self.app_key}-search-{row['_id']}"
                    url = reader.lookup_url(row.get("url_id"))
                    parsed_profile.search_terms.append(
                        SearchTermEntry(
                            external_search_id=external_id,
                            search_term=str(row.get("term") or ""),
                            url=url,
                            search_time=normalize_timestamp(None),
                            evidence_id=source.evidence_id,
                            metadata={"search_engine": extract_domain(url), "domain": extract_domain(url)},
                        )
                    )
                    timeline_events.append(
                        ParsedTimelineEvent(
                            event_type="search_performed",
                            title="Search Performed",
                            description=str(row.get("term") or "")[:120],
                            event_timestamp_utc=normalize_timestamp(None),
                            dedup_key=f"browser:{self.app_key}:search_performed:{external_id}",
                            evidence_id=source.evidence_id,
                            metadata={"app_key": self.app_key},
                        )
                    )
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse search term row: {exc}")

            for row in reader.iter_cookies():
                try:
                    external_id = f"{self.app_key}-cookie-{row['_id']}"
                    created = normalize_timestamp(int(row["created_time"])) if row.get("created_time") else None
                    parsed_profile.cookies.append(
                        CookieMetadata(
                            external_cookie_id=external_id,
                            host=row.get("host"),
                            name=row.get("name"),
                            path=row.get("path"),
                            created_time=created,
                            expires_time=normalize_timestamp(int(row["expires_time"])) if row.get("expires_time") else None,
                            secure=bool(row.get("secure")),
                            http_only=bool(row.get("http_only")),
                            evidence_id=source.evidence_id,
                            metadata={"note": "cookie value not parsed"},
                        )
                    )
                    if created:
                        timeline_events.append(
                            ParsedTimelineEvent(
                                event_type="cookie_created",
                                title="Cookie Created",
                                description=f"{row.get('host') or ''}/{row.get('name') or ''}"[:120],
                                event_timestamp_utc=created,
                                dedup_key=f"browser:{self.app_key}:cookie_created:{external_id}",
                                evidence_id=source.evidence_id,
                                metadata={"app_key": self.app_key},
                            )
                        )
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse cookie row: {exc}")

            for row in reader.iter_sessions():
                try:
                    external_id = f"{self.app_key}-session-{row['_id']}"
                    started = normalize_timestamp(int(row["started_time"])) if row.get("started_time") else None
                    ended = normalize_timestamp(int(row["ended_time"])) if row.get("ended_time") else None
                    parsed_profile.sessions.append(
                        SessionMetadata(
                            external_session_id=external_id,
                            session_type=row.get("session_type"),
                            started_time=started,
                            ended_time=ended,
                            tab_count=int(row.get("tab_count") or 0),
                            evidence_id=source.evidence_id,
                        )
                    )
                    if started:
                        timeline_events.append(
                            ParsedTimelineEvent(
                                event_type="session_started",
                                title="Session Started",
                                description=row.get("session_type"),
                                event_timestamp_utc=started,
                                dedup_key=f"browser:{self.app_key}:session_started:{external_id}",
                                evidence_id=source.evidence_id,
                                metadata={"app_key": self.app_key},
                            )
                        )
                    if ended:
                        timeline_events.append(
                            ParsedTimelineEvent(
                                event_type="session_ended",
                                title="Session Ended",
                                description=row.get("session_type"),
                                event_timestamp_utc=ended,
                                dedup_key=f"browser:{self.app_key}:session_ended:{external_id}",
                                evidence_id=source.evidence_id,
                                metadata={"app_key": self.app_key},
                            )
                        )
                    if row.get("session_type") and "restore" in str(row.get("session_type")).lower():
                        timeline_events.append(
                            ParsedTimelineEvent(
                                event_type="session_restored",
                                title="Session Restored",
                                description=row.get("session_type"),
                                event_timestamp_utc=started or ended or normalize_timestamp(None),
                                dedup_key=f"browser:{self.app_key}:session_restored:{external_id}",
                                evidence_id=source.evidence_id,
                                metadata={"app_key": self.app_key},
                            )
                        )
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse session row: {exc}")

            for row in reader.iter_autofill():
                try:
                    external_id = f"{self.app_key}-autofill-{row['_id']}"
                    parsed_profile.autofill.append(
                        AutofillMetadata(
                            external_autofill_id=external_id,
                            field_name=row.get("field_name"),
                            created_time=normalize_timestamp(int(row["created_time"])) if row.get("created_time") else None,
                            last_used_time=normalize_timestamp(int(row["last_used_time"])) if row.get("last_used_time") else None,
                            use_count=int(row.get("use_count") or 0),
                            evidence_id=source.evidence_id,
                            metadata={"note": "autofill values not parsed"},
                        )
                    )
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse autofill row: {exc}")

            for row in reader.iter_extensions():
                try:
                    external_id = f"{self.app_key}-ext-{row['_id']}"
                    parsed_profile.extensions.append(
                        ExtensionMetadata(
                            external_extension_id=external_id,
                            name=row.get("name"),
                            version=row.get("version"),
                            enabled=bool(row.get("enabled", 1)),
                            evidence_id=source.evidence_id,
                            metadata={"action": row.get("action")},
                        )
                    )
                    timeline_events.extend(
                        extension_timeline_events(
                            row,
                            app_key=self.app_key,
                            external_id=external_id,
                            evidence_id=source.evidence_id,
                        )
                    )
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse extension row: {exc}")

            for row in reader.iter_tabs():
                try:
                    external_id = f"{self.app_key}-tab-{row['_id']}"
                    parsed_profile.tabs.append(
                        TabEntry(
                            external_tab_id=external_id,
                            url=row.get("url"),
                            title=row.get("title"),
                            last_accessed=normalize_timestamp(int(row["last_accessed"])) if row.get("last_accessed") else None,
                            evidence_id=source.evidence_id,
                            metadata={"tab_state": row.get("tab_state") or "open"},
                        )
                    )
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse tab row: {exc}")

            for row in reader.iter_cache_index():
                try:
                    external_id = f"{self.app_key}-cache-{row['_id']}"
                    parsed_profile.cache_index.append(
                        CacheIndexEntry(
                            external_cache_id=external_id,
                            url=row.get("url"),
                            cache_key=row.get("cache_key"),
                            last_updated=normalize_timestamp(int(row["last_updated"])) if row.get("last_updated") else None,
                            evidence_id=source.evidence_id,
                        )
                    )
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse cache row: {exc}")

            for row in reader.iter_favicons():
                try:
                    external_id = f"{self.app_key}-favicon-{row['_id']}"
                    parsed_profile.favicons.append(
                        FaviconEntry(
                            external_favicon_id=external_id,
                            url=row.get("url"),
                            icon_url=row.get("icon_url"),
                            last_updated=normalize_timestamp(int(row["last_updated"])) if row.get("last_updated") else None,
                            evidence_id=source.evidence_id,
                        )
                    )
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse favicon row: {exc}")

            enrich_history_advanced(
                reader,
                parsed_profile,
                timeline_events,
                app_key=self.app_key,
                evidence_id=source.evidence_id,
                warnings=parsed.warnings,
            )

        parsed.profiles.append(parsed_profile)
        parsed.timeline_events.extend(timeline_events)
        return parsed
