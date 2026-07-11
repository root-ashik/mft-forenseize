"""Mozilla Firefox browser parser."""

from __future__ import annotations

from pathlib import Path
from typing import List, Set

from core.browser.errors import ParserValidationResult
from core.browser.firefox_config import FIREFOX_DATABASE_FILENAMES, FIREFOX_PACKAGES
from core.browser.models import BookmarkEntry, BrowserProfile, CookieMetadata, DownloadEntry, HistoryEntry, ParsedBrowserProfile, SearchTermEntry
from core.browser.parser_base import BrowserParser, ParsedBrowserData, ParsedTimelineEvent, ParserContext, ParserSource
from core.browser.parsers.chromium_db_reader import normalize_timestamp
from core.browser.parsers.firefox_db_reader import FirefoxDatabaseReader, validate_firefox_database

_config = FIREFOX_PACKAGES["org.mozilla.firefox"]


class FirefoxParser(BrowserParser):
    app_key = _config.app_key
    display_name = _config.display_name
    package_names = (_config.package_name,)

    def discover(self, context: ParserContext) -> List[ParserSource]:
        evidence_root = Path(context.evidence_root)
        sources: List[ParserSource] = []
        seen: Set[str] = set()
        for root in (evidence_root / f"{self.app_key}_databases", evidence_root / "browser_artifacts", evidence_root):
            if not root.exists():
                continue
            for pattern in ("*.sqlite", "*.db"):
                for candidate in root.rglob(pattern):
                    if candidate.name not in FIREFOX_DATABASE_FILENAMES:
                        continue
                    resolved = str(candidate.resolve())
                    if resolved in seen:
                        continue
                    sources.append(
                        ParserSource(
                            path=resolved,
                            description=f"Firefox database ({candidate.name})",
                            metadata={"package": _config.package_name, "filename": candidate.name},
                        )
                    )
                    seen.add(resolved)
        return sources

    def validate(self, context: ParserContext, source: ParserSource) -> bool:
        return self.validate_source(context, source).is_valid

    def validate_source(self, context: ParserContext, source: ParserSource) -> ParserValidationResult:
        if source.metadata.get("filename") != "places.sqlite":
            return ParserValidationResult.fail("Only places.sqlite is parsed in this phase; other Firefox artifacts are metadata-only")
        return validate_firefox_database(source.path)

    def parse(self, context: ParserContext, source: ParserSource) -> ParsedBrowserData:
        validation = self.validate_source(context, source)
        if not validation.is_valid:
            return ParsedBrowserData(warnings=validation.errors)
        parsed = ParsedBrowserData(warnings=list(validation.warnings))
        profile = BrowserProfile(
            case_number=context.case_number,
            device_uid=context.device_uid,
            app_key=self.app_key,
            external_profile_id=f"{self.app_key}-default",
            profile_name="Default",
            profile_path=source.path,
            evidence_id=source.evidence_id,
        )
        parsed_profile = ParsedBrowserProfile(profile=profile)
        with FirefoxDatabaseReader(source.path) as reader:
            parsed.warnings.extend(reader.warnings)
            for row in reader.iter_places():
                try:
                    external_id = f"firefox-hist-{row.place_id}"
                    last_visit = normalize_timestamp(row.last_visit_date)
                    parsed_profile.history.append(
                        HistoryEntry(
                            external_history_id=external_id,
                            url=row.url,
                            title=row.title,
                            visit_count=row.visit_count,
                            last_visit_time=last_visit,
                            evidence_id=source.evidence_id,
                        )
                    )
                    parsed.timeline_events.append(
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
                    parsed.warnings.append(f"Failed to parse Firefox place {row.place_id}: {exc}")
            for row in reader.iter_bookmarks():
                try:
                    external_id = f"firefox-bm-{row['id']}"
                    parsed_profile.bookmarks.append(
                        BookmarkEntry(
                            external_bookmark_id=external_id,
                            title=row["title"],
                            date_added=normalize_timestamp(int(row["dateAdded"])) if row["dateAdded"] else None,
                            evidence_id=source.evidence_id,
                        )
                    )
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse Firefox bookmark: {exc}")
            for row in reader.iter_downloads():
                try:
                    external_id = f"firefox-dl-{row['id']}"
                    parsed_profile.downloads.append(
                        DownloadEntry(
                            external_download_id=external_id,
                            url=row["source"] if "source" in row.keys() else None,
                            target_path=row["target"] if "target" in row.keys() else None,
                            start_time=normalize_timestamp(int(row["startTime"])) if row["startTime"] else None,
                            end_time=normalize_timestamp(int(row["endTime"])) if "endTime" in row.keys() and row["endTime"] else None,
                            evidence_id=source.evidence_id,
                        )
                    )
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse Firefox download: {exc}")
            for row in reader.iter_cookies():
                try:
                    external_id = f"firefox-cookie-{row['id']}"
                    parsed_profile.cookies.append(
                        CookieMetadata(
                            external_cookie_id=external_id,
                            host=row["host"],
                            name=row["name"],
                            path=row["path"],
                            created_time=normalize_timestamp(int(row["creationTime"])) if "creationTime" in row.keys() and row["creationTime"] else None,
                            evidence_id=source.evidence_id,
                            metadata={"note": "cookie value not parsed"},
                        )
                    )
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse Firefox cookie metadata: {exc}")
        parsed.profiles.append(parsed_profile)
        return parsed
