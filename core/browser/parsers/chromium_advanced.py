"""Phase 7.2 advanced Chromium artifact parsing helpers."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

from core.browser.models import (
    DomainEntry,
    DownloadEntry,
    NavigationEntry,
    ParsedBrowserProfile,
    PermissionMetadata,
    StorageMetadata,
    TopSiteEntry,
)
from core.browser.parser_base import ParsedTimelineEvent
from core.browser.parsers.chromium_db_reader import (
    ChromiumDatabaseReader,
    TopSitesDatabaseReader,
    normalize_timestamp,
)
from core.browser.parsers.chromium_schema import (
    DOWNLOAD_STATE_COMPLETED,
    DOWNLOAD_STATE_IN_PROGRESS,
    DOWNLOAD_STATE_INTERRUPTED,
)
from core.browser.parsers.preferences_reader import iter_permissions, iter_storage_metadata, profile_metadata
from core.browser.url_utils import extract_domain


def enrich_history_advanced(
    reader: ChromiumDatabaseReader,
    parsed_profile: ParsedBrowserProfile,
    timeline_events: List[ParsedTimelineEvent],
    *,
    app_key: str,
    evidence_id: Optional[int],
    warnings: List[str],
) -> None:
    domain_stats: Dict[str, Dict[str, int | str | None]] = defaultdict(lambda: {"visit_count": 0, "typed_count": 0, "last_visit_time": None})
    redirect_chains = reader.build_redirect_chains()

    for visit in reader.iter_visits():
        try:
            url, title = reader.lookup_url_title(visit.url_id)
            if not url:
                continue
            external_id = f"{app_key}-nav-{visit.visit_id}"
            visit_time = normalize_timestamp(visit.visit_time)
            chain = redirect_chains.get(visit.visit_id)
            parsed_profile.navigation.append(
                NavigationEntry(
                    external_navigation_id=external_id,
                    url=url,
                    title=title,
                    visit_time=visit_time,
                    transition=str(visit.transition) if visit.transition is not None else None,
                    from_visit_id=visit.from_visit,
                    redirect_chain=json.dumps(chain) if chain else None,
                    evidence_id=evidence_id,
                    metadata={"visit_duration": visit.visit_duration},
                )
            )
            domain = extract_domain(url)
            if domain:
                stats = domain_stats[domain]
                stats["visit_count"] = int(stats["visit_count"]) + 1
                stats["last_visit_time"] = visit_time
        except Exception as exc:
            warnings.append(f"Failed to parse navigation visit {visit.visit_id}: {exc}")

    for row in parsed_profile.history:
        domain = extract_domain(row.url)
        if not domain:
            continue
        stats = domain_stats[domain]
        stats["visit_count"] = int(stats["visit_count"]) + row.visit_count
        stats["typed_count"] = int(stats["typed_count"]) + row.typed_count
        if row.last_visit_time:
            stats["last_visit_time"] = row.last_visit_time
        if row.typed_count > 0:
            row.metadata["typed_url"] = True

    for domain, stats in domain_stats.items():
        parsed_profile.domains.append(
            DomainEntry(
                external_domain_id=f"{app_key}-domain-{domain}",
                domain=domain,
                visit_count=int(stats["visit_count"]),
                typed_count=int(stats["typed_count"]),
                last_visit_time=stats["last_visit_time"] if isinstance(stats["last_visit_time"], str) else None,
                evidence_id=evidence_id,
            )
        )


def download_state_and_events(
    row,
    *,
    app_key: str,
    external_id: str,
    start_time: str,
    evidence_id: Optional[int],
    redirect_chain: Optional[List[str]] = None,
) -> Tuple[str, List[ParsedTimelineEvent]]:
    events: List[ParsedTimelineEvent] = []
    if row.state == DOWNLOAD_STATE_COMPLETED:
        state = "completed"
        events.append(
            ParsedTimelineEvent(
                event_type="download_completed",
                title="Download Completed",
                description=(row.target_path or row.url or "")[:120],
                event_timestamp_utc=start_time,
                dedup_key=f"browser:{app_key}:download_completed:{external_id}",
                evidence_id=evidence_id,
                metadata={"app_key": app_key, "redirect_chain": redirect_chain},
            )
        )
    elif row.state == DOWNLOAD_STATE_IN_PROGRESS:
        state = "in_progress"
        events.append(
            ParsedTimelineEvent(
                event_type="download_started",
                title="Download Started",
                description=(row.target_path or row.url or "")[:120],
                event_timestamp_utc=start_time,
                dedup_key=f"browser:{app_key}:download_started:{external_id}",
                evidence_id=evidence_id,
                metadata={"app_key": app_key},
            )
        )
    elif row.state == DOWNLOAD_STATE_INTERRUPTED:
        state = "interrupted"
        events.append(
            ParsedTimelineEvent(
                event_type="download_interrupted",
                title="Download Interrupted",
                description=(row.target_path or row.url or "")[:120],
                event_timestamp_utc=start_time,
                dedup_key=f"browser:{app_key}:download_interrupted:{external_id}",
                evidence_id=evidence_id,
                metadata={"app_key": app_key},
            )
        )
    else:
        state = "unknown"
        events.append(
            ParsedTimelineEvent(
                event_type="download_started",
                title="Download Started",
                description=(row.target_path or row.url or "")[:120],
                event_timestamp_utc=start_time,
                dedup_key=f"browser:{app_key}:download_started:{external_id}",
                evidence_id=evidence_id,
                metadata={"app_key": app_key},
            )
        )
    return state, events


def bookmark_timeline_events(
    row: Dict,
    *,
    app_key: str,
    external_id: str,
    date_added: Optional[str],
    evidence_id: Optional[int],
) -> List[ParsedTimelineEvent]:
    events: List[ParsedTimelineEvent] = []
    if row.get("deleted"):
        events.append(
            ParsedTimelineEvent(
                event_type="bookmark_deleted",
                title="Bookmark Deleted",
                description=(row.get("title") or row.get("url") or "")[:120],
                event_timestamp_utc=date_added or normalize_timestamp(None),
                dedup_key=f"browser:{app_key}:bookmark_deleted:{external_id}",
                evidence_id=evidence_id,
                metadata={"app_key": app_key},
            )
        )
    elif row.get("modified"):
        modified_time = normalize_timestamp(int(row["modified"]))
        events.append(
            ParsedTimelineEvent(
                event_type="bookmark_modified",
                title="Bookmark Modified",
                description=(row.get("title") or row.get("url") or "")[:120],
                event_timestamp_utc=modified_time,
                dedup_key=f"browser:{app_key}:bookmark_modified:{external_id}",
                evidence_id=evidence_id,
                metadata={"app_key": app_key},
            )
        )
    else:
        events.append(
            ParsedTimelineEvent(
                event_type="bookmark_created",
                title="Bookmark Created",
                description=(row.get("title") or row.get("url") or "")[:120],
                event_timestamp_utc=date_added or normalize_timestamp(None),
                dedup_key=f"browser:{app_key}:bookmark_created:{external_id}",
                evidence_id=evidence_id,
                metadata={"app_key": app_key, "folder_hierarchy": row.get("folder"), "parent_id": row.get("parent_id")},
            )
        )
    return events


def extension_timeline_events(
    row: Dict,
    *,
    app_key: str,
    external_id: str,
    evidence_id: Optional[int],
) -> List[ParsedTimelineEvent]:
    action = str(row.get("action") or ("install" if row.get("enabled", 1) else "remove")).lower()
    install_time = normalize_timestamp(int(row["install_time"])) if row.get("install_time") else normalize_timestamp(None)
    if "remove" in action or "uninstall" in action:
        return [
            ParsedTimelineEvent(
                event_type="extension_removed",
                title="Extension Removed",
                description=(row.get("name") or external_id)[:120],
                event_timestamp_utc=install_time,
                dedup_key=f"browser:{app_key}:extension_removed:{external_id}",
                evidence_id=evidence_id,
                metadata={"app_key": app_key},
            )
        ]
    return [
        ParsedTimelineEvent(
            event_type="extension_installed",
            title="Extension Installed",
            description=(row.get("name") or external_id)[:120],
            event_timestamp_utc=install_time,
            dedup_key=f"browser:{app_key}:extension_installed:{external_id}",
            evidence_id=evidence_id,
            metadata={"app_key": app_key, "version": row.get("version")},
        )
    ]


def parse_top_sites_source(path: str, *, app_key: str, evidence_id: Optional[int], warnings: List[str]) -> List[TopSiteEntry]:
    entries: List[TopSiteEntry] = []
    with TopSitesDatabaseReader(path) as reader:
        warnings.extend(reader.warnings)
        for row in reader.iter_top_sites():
            try:
                entries.append(
                    TopSiteEntry(
                        external_top_site_id=f"{app_key}-top-{row.site_id}",
                        url=row.url,
                        title=row.title,
                        url_rank=row.url_rank,
                        last_updated=normalize_timestamp(row.last_updated),
                        evidence_id=evidence_id,
                    )
                )
            except Exception as exc:
                warnings.append(f"Failed to parse top site {row.site_id}: {exc}")
    return entries


def parse_preferences_source(
    path: str,
    *,
    app_key: str,
    evidence_id: Optional[int],
    warnings: List[str],
) -> Tuple[List[PermissionMetadata], List[StorageMetadata], Dict[str, object], List[ParsedTimelineEvent]]:
    permissions: List[PermissionMetadata] = []
    storage: List[StorageMetadata] = []
    events: List[ParsedTimelineEvent] = []
    try:
        for index, (permission_type, origin, setting) in enumerate(iter_permissions(path)):
            external_id = f"{app_key}-perm-{index}"
            permissions.append(
                PermissionMetadata(
                    external_permission_id=external_id,
                    permission_type=permission_type,
                    origin=origin,
                    setting=setting,
                    evidence_id=evidence_id,
                )
            )
        for index, (storage_type, origin, name) in enumerate(iter_storage_metadata(path)):
            storage.append(
                StorageMetadata(
                    external_storage_id=f"{app_key}-storage-{storage_type}-{index}",
                    storage_type=storage_type,
                    origin=origin,
                    name=name,
                    evidence_id=evidence_id,
                    metadata={"note": "storage values not parsed"},
                )
            )
        profile = profile_metadata(path)
        if profile.get("name"):
            events.append(
                ParsedTimelineEvent(
                    event_type="profile_created",
                    title="Profile Created",
                    description=str(profile.get("name"))[:120],
                    event_timestamp_utc=normalize_timestamp(None),
                    dedup_key=f"browser:{app_key}:profile_created:{profile.get('name')}",
                    evidence_id=evidence_id,
                    metadata={"app_key": app_key, **profile},
                )
            )
    except Exception as exc:
        warnings.append(f"Failed to parse preferences metadata: {exc}")
    return permissions, storage, profile_metadata(path), events
