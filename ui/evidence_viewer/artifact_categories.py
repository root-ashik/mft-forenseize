"""Artifact-centric investigation categories for the Evidence Explorer.

Maps professional forensic workflow categories (Messages, Calls, Images, …)
to evidence-repository filter scopes. Pure functions — no Qt dependency.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.evidence.classifier import EvidenceExtensions


@dataclass(frozen=True)
class ArtifactCategory:
    key: str
    label: str
    icon: str
    description: str = ""


@dataclass(frozen=True)
class ArtifactSource:
    key: str
    label: str
    icon: str
    scope: Dict[str, Any]
    count: int = 0
    last_activity: Optional[str] = None


# Left-panel investigation categories (artifact-centric, not folder-centric).
INVESTIGATION_CATEGORIES: Tuple[ArtifactCategory, ...] = (
    ArtifactCategory("all", "All Evidence", "📁", "Complete evidence inventory"),
    ArtifactCategory("messages", "Messages", "💬", "Chat databases and messaging artifacts"),
    ArtifactCategory("calls", "Calls", "📞", "Call logs and VoIP call records"),
    ArtifactCategory("contacts", "Contacts", "👥", "Device and app contact stores"),
    ArtifactCategory("images", "Images", "🖼", "Photos, screenshots, and image attachments"),
    ArtifactCategory("videos", "Videos", "🎥", "Video files and recordings"),
    ArtifactCategory("audio", "Audio", "🎵", "Voice notes, music, and audio files"),
    ArtifactCategory("documents", "Documents", "📄", "PDFs, office files, archives"),
    ArtifactCategory("email", "Email", "📧", "Email databases and message stores"),
    ArtifactCategory("browser", "Browser", "🌐", "Browser history, cookies, downloads"),
    ArtifactCategory("locations", "Locations", "📍", "GPS, maps, and location artifacts"),
    ArtifactCategory("applications", "Applications", "📱", "Installed apps and APKs"),
    ArtifactCategory("system", "System Artifacts", "⚙", "Logs, accounts, notifications"),
    ArtifactCategory("bookmarks", "Bookmarks", "⭐", "Flagged evidence items"),
    ArtifactCategory("deleted", "Deleted & Recovered", "🗑", "Deleted and recovered files"),
    ArtifactCategory("timeline", "Timeline", "🧠", "Timeline-linked evidence"),
)

_MESSAGING_APPS: Tuple[Tuple[str, str, str], ...] = (
    ("whatsapp", "WhatsApp", "WA"),
    ("telegram", "Telegram", "TG"),
    ("signal", "Signal", "SG"),
    ("messenger", "Messenger", "MSG"),
    ("instagram", "Instagram", "IG"),
    ("sms", "SMS / MMS", "SMS"),
)

_IMAGE_EXTENSIONS = tuple(sorted(EvidenceExtensions.IMAGE))
_VIDEO_EXTENSIONS = tuple(sorted(EvidenceExtensions.VIDEO))
_AUDIO_EXTENSIONS = tuple(sorted(EvidenceExtensions.AUDIO))
_DOCUMENT_EXTENSIONS = tuple(sorted(EvidenceExtensions.DOCUMENT | EvidenceExtensions.TEXT | EvidenceExtensions.APK))
_DATABASE_EXTENSIONS = tuple(sorted(EvidenceExtensions.DATABASE))

_DELETED_TYPE_SOURCES: Tuple[Tuple[str, str, str], ...] = (
    ("all", "All Files", "📁"),
    ("images", "Images", "🖼"),
    ("videos", "Videos", "🎥"),
    ("audio", "Audio", "🎵"),
    ("documents", "Documents", "📄"),
    ("databases", "Databases", "🗄"),
)


def deleted_type_extension_groups() -> Dict[str, Tuple[str, ...]]:
    """Extension groups used for Deleted & Recovered file-type sub-sources."""
    return {
        "images": _IMAGE_EXTENSIONS,
        "videos": _VIDEO_EXTENSIONS,
        "audio": _AUDIO_EXTENSIONS,
        "documents": _DOCUMENT_EXTENSIONS,
        "databases": _DATABASE_EXTENSIONS,
    }


def _sum_matching(category_counts: Dict[str, int], predicate) -> int:
    return sum(count for category, count in category_counts.items() if predicate(category))


def _categories_for_app(app_prefix: str) -> List[str]:
    return [
        f"{app_prefix} Chats",
        f"{app_prefix} Images",
        f"{app_prefix} Videos",
        f"{app_prefix} Audio",
        f"{app_prefix} Documents",
        f"{app_prefix} Databases",
        f"{app_prefix} Backups",
        f"{app_prefix} Preferences",
    ]


def count_for_investigation_category(
    category_key: str,
    *,
    category_counts: Dict[str, int],
    total_count: int,
    bookmarked_count: int,
    deleted_count: int = 0,
    recovered_count: int = 0,
    timeline_count: int = 0,
) -> int:
    """Return artifact count for a left-panel investigation category."""
    if category_key == "all":
        return total_count
    if category_key == "bookmarks":
        return bookmarked_count
    if category_key == "deleted":
        return deleted_count + recovered_count
    if category_key == "timeline":
        return timeline_count
    if category_key == "messages":
        total = 0
        for app_prefix, _, _ in _MESSAGING_APPS:
            if app_prefix == "sms":
                total += category_counts.get("SMS", 0)
                continue
            prefix = app_prefix.capitalize() if app_prefix != "whatsapp" else "WhatsApp"
            if app_prefix == "telegram":
                prefix = "Telegram"
            elif app_prefix == "signal":
                prefix = "Signal"
            elif app_prefix == "messenger":
                prefix = "Messenger"
            elif app_prefix == "instagram":
                prefix = "Instagram"
            total += sum(
                count for cat, count in category_counts.items() if cat.startswith(prefix)
            )
        return total
    if category_key == "calls":
        return category_counts.get("Call Logs", 0) + _sum_matching(
            category_counts, lambda c: "call" in c.lower() or "Call" in c
        )
    if category_key == "contacts":
        return category_counts.get("Contacts", 0) + _sum_matching(
            category_counts, lambda c: "contact" in c.lower()
        )
    if category_key == "images":
        return category_counts.get("Images", 0) + _sum_matching(
            category_counts, lambda c: "Images" in c or c == "Images"
        )
    if category_key == "videos":
        return category_counts.get("Videos", 0) + _sum_matching(
            category_counts, lambda c: "Videos" in c or "Video" in c
        )
    if category_key == "audio":
        return category_counts.get("Audio", 0) + _sum_matching(
            category_counts, lambda c: "Audio" in c
        )
    if category_key == "documents":
        return category_counts.get("Documents", 0) + category_counts.get("Downloads", 0) + _sum_matching(
            category_counts, lambda c: "Documents" in c
        )
    if category_key == "email":
        return _sum_matching(category_counts, lambda c: "mail" in c.lower() or "Email" in c)
    if category_key == "browser":
        return _sum_matching(category_counts, lambda c: c.startswith("Browser") or "Browser" in c)
    if category_key == "locations":
        return _sum_matching(
            category_counts, lambda c: "location" in c.lower() or "gps" in c.lower() or "map" in c.lower()
        )
    if category_key == "applications":
        return category_counts.get("Applications", 0) + _sum_matching(
            category_counts, lambda c: c == "Applications"
        )
    if category_key == "system":
        return _sum_matching(
            category_counts,
            lambda c: c in {"Logs", "Device Information", "Accounts", "Hashes"}
            or c.startswith("Device")
            or "System" in c,
        )
    return 0


def scope_for_investigation_category(category_key: str) -> Dict[str, Any]:
    """Map an investigation category key to an evidence-repository filter scope."""
    if category_key == "all":
        return {"scope": "all", "artifact_category": category_key}
    if category_key == "bookmarks":
        return {"scope": "bookmarked", "artifact_category": category_key}
    if category_key == "deleted":
        return {"scope": "artifact_category", "artifact_category": category_key, "status_flags": ["deleted", "recovered"]}
    if category_key == "timeline":
        return {"scope": "artifact_category", "artifact_category": category_key, "timeline_linked": True}
    return {"scope": "artifact_category", "artifact_category": category_key}


def scope_for_source(category_key: str, source_key: str) -> Dict[str, Any]:
    """Map a center-panel source (e.g. WhatsApp under Messages) to a filter scope."""
    if source_key == "all":
        return scope_for_investigation_category(category_key)
    if category_key == "messages":
        if source_key == "sms":
            return {"scope": "category", "category": "SMS", "artifact_category": category_key, "source_key": source_key}
        prefix_map = {
            "whatsapp": "WhatsApp",
            "telegram": "Telegram",
            "signal": "Signal",
            "messenger": "Messenger",
            "instagram": "Instagram",
        }
        prefix = prefix_map.get(source_key)
        if prefix:
            return {
                "scope": "category",
                "category_prefix": prefix,
                "artifact_category": category_key,
                "source_key": source_key,
            }
    if category_key == "browser" and source_key in {"chrome", "firefox", "edge", "brave", "samsung"}:
        return {
            "scope": "category",
            "category_prefix": f"Browser {source_key.capitalize()}",
            "artifact_category": category_key,
            "source_key": source_key,
        }
    if category_key == "deleted":
        base = {"scope": "artifact_category", "artifact_category": "deleted"}
        if source_key == "deleted":
            return {**base, "status_flags": ["deleted"], "source_key": source_key}
        if source_key == "recovered":
            return {**base, "status_flags": ["recovered"], "source_key": source_key}
        type_map = {
            "images": _IMAGE_EXTENSIONS,
            "videos": _VIDEO_EXTENSIONS,
            "audio": _AUDIO_EXTENSIONS,
            "documents": _DOCUMENT_EXTENSIONS,
            "databases": _DATABASE_EXTENSIONS,
        }
        if source_key in type_map:
            return {
                **base,
                "status_flags": ["deleted", "recovered"],
                "extension_in": list(type_map[source_key]),
                "source_key": source_key,
            }
        return scope_for_investigation_category(category_key)
    if category_key in {"images", "videos", "audio", "documents"} and source_key != "all":
        if source_key == "deleted":
            return {
                "scope": "artifact_category",
                "artifact_category": category_key,
                "status_flags": ["deleted"],
            }
        if source_key == "recovered":
            return {
                "scope": "artifact_category",
                "artifact_category": category_key,
                "status_flags": ["recovered"],
            }
        prefix_map = {
            "whatsapp": "WhatsApp",
            "telegram": "Telegram",
            "signal": "Signal",
            "camera": "Images",
            "downloads": "Downloads",
        }
        mapped = prefix_map.get(source_key)
        if mapped:
            media_suffix = {
                "images": "Images",
                "videos": "Videos",
                "audio": "Audio",
                "documents": "Documents",
            }[category_key]
            if source_key in {"camera", "downloads"}:
                return {
                    "scope": "category",
                    "category": mapped if source_key == "downloads" else "Images",
                    "artifact_category": category_key,
                    "source_key": source_key,
                }
            return {
                "scope": "category",
                "category": f"{mapped} {media_suffix}",
                "artifact_category": category_key,
                "source_key": source_key,
            }
    return scope_for_investigation_category(category_key)


def sources_for_category(
    category_key: str,
    *,
    category_counts: Dict[str, int],
) -> List[ArtifactSource]:
    """Build center-panel source list for the selected investigation category."""
    if category_key in {"all", "bookmarks", "timeline"}:
        return []

    sources: List[ArtifactSource] = []

    if category_key == "messages":
        for key, label, icon in _MESSAGING_APPS:
            if key == "sms":
                count = category_counts.get("SMS", 0)
            else:
                prefix = label
                count = sum(c for cat, c in category_counts.items() if cat.startswith(prefix))
            if count == 0:
                continue
            sources.append(
                ArtifactSource(
                    key=key,
                    label=label,
                    icon=icon,
                    scope=scope_for_source(category_key, key),
                    count=count,
                )
            )
        return sources

    if category_key == "browser":
        browsers = ("Chrome", "Firefox", "Edge", "Brave", "Samsung")
        for browser in browsers:
            count = sum(c for cat, c in category_counts.items() if browser in cat)
            if count == 0:
                continue
            sources.append(
                ArtifactSource(
                    key=browser.lower(),
                    label=browser,
                    icon="🌐",
                    scope=scope_for_source(category_key, browser.lower()),
                    count=count,
                )
            )
        return sources

    if category_key in {"images", "videos", "audio", "documents"}:
        generic = category_counts.get(
            {"images": "Images", "videos": "Videos", "audio": "Audio", "documents": "Documents"}[category_key],
            0,
        )
        sub_sources = [
            ("camera", "Camera", "📷"),
            ("screenshots", "Screenshots", "🖼"),
            ("whatsapp", "WhatsApp", "WA"),
            ("telegram", "Telegram", "TG"),
            ("downloads", "Downloads", "⬇"),
            ("deleted", "Deleted", "🗑"),
            ("recovered", "Recovered", "♻"),
        ]
        for key, label, icon in sub_sources:
            scope = scope_for_source(category_key, key)
            if key == "deleted":
                count = 0  # filled via flags in query
            elif key == "recovered":
                count = 0
            elif key in {"camera", "screenshots"} and category_key == "images":
                count = generic if key == "camera" else 0
            elif key == "downloads":
                if category_key in {"images", "videos", "audio"}:
                    continue
                count = category_counts.get("Downloads", 0)
            else:
                prefix = label if label not in {"Deleted", "Recovered"} else ""
                media = {"images": "Images", "videos": "Videos", "audio": "Audio", "documents": "Documents"}[category_key]
                count = category_counts.get(f"{prefix} {media}", 0) if prefix else 0
            if count == 0 and key not in {"deleted", "recovered"}:
                continue
            sources.append(ArtifactSource(key=key, label=label, icon=icon, scope=scope, count=count))
        if generic and not any(source.key == "camera" for source in sources) and category_key == "images":
            sources.insert(0, ArtifactSource("camera", "All Images", "🖼", scope_for_investigation_category(category_key), generic))
        return sources

    if category_key == "applications":
        count = category_counts.get("Applications", 0)
        if count:
            sources.append(ArtifactSource("installed", "Installed Apps", "📱", scope_for_investigation_category(category_key), count))
        return sources

    if category_key == "contacts":
        count = category_counts.get("Contacts", 0)
        if count:
            sources.append(ArtifactSource("device", "Device Contacts", "👤", scope_for_investigation_category(category_key), count))
        return sources

    if category_key == "calls":
        count = category_counts.get("Call Logs", 0)
        if count:
            sources.append(ArtifactSource("phone", "Phone Calls", "📞", scope_for_investigation_category(category_key), count))
        return sources

    if category_key == "deleted":
        total_count = category_counts.get("_deleted_or_recovered_count", 0)
        if not total_count:
            total_count = category_counts.get("_deleted_flag_count", 0) + category_counts.get(
                "_recovered_flag_count", 0
            )
        for key, label, icon in _DELETED_TYPE_SOURCES:
            if key == "all":
                count = total_count
            else:
                count = category_counts.get(f"_deleted_{key}_count", 0)
            if count == 0 and key != "all":
                continue
            scope = (
                scope_for_investigation_category(category_key)
                if key == "all"
                else scope_for_source(category_key, key)
            )
            sources.append(ArtifactSource(key=key, label=label, icon=icon, scope=scope, count=count))

        deleted_scope = {"scope": "artifact_category", "artifact_category": "deleted", "status_flags": ["deleted"]}
        recovered_scope = {"scope": "artifact_category", "artifact_category": "deleted", "status_flags": ["recovered"]}
        deleted_count = category_counts.get("_deleted_flag_count", 0)
        recovered_count = category_counts.get("_recovered_flag_count", 0)
        if deleted_count:
            sources.append(ArtifactSource("deleted", "Deleted Only", "🗑", deleted_scope, deleted_count))
        if recovered_count:
            sources.append(ArtifactSource("recovered", "Recovered Only", "♻", recovered_scope, recovered_count))
        return sources

    return sources


_MEDIA_CATEGORY_FILTERS: Dict[str, Tuple[Tuple[str, ...], List[str]]] = {
    "images": (_IMAGE_EXTENSIONS, ["Images", "WhatsApp Images", "Telegram Images"]),
    "videos": (_VIDEO_EXTENSIONS, ["Videos", "WhatsApp Videos", "Telegram Videos"]),
    "audio": (_AUDIO_EXTENSIONS, ["Audio", "WhatsApp Audio", "Telegram Audio"]),
    "documents": (_DOCUMENT_EXTENSIONS, ["Documents", "Downloads", "WhatsApp Documents", "Telegram Documents"]),
}


def _apply_media_type_filters(
    result: Dict[str, Any],
    artifact_category: Optional[str],
    scope: Dict[str, Any],
) -> None:
    media = _MEDIA_CATEGORY_FILTERS.get(artifact_category or "")
    if media is None:
        return
    extensions, prefixes = media
    result["extension_in"] = list(extensions)
    if not scope.get("category") and not scope.get("category_prefix") and not scope.get("category_in"):
        result["category_prefix_in"] = prefixes


def apply_artifact_scope_to_query_kwargs(
    scope: Dict[str, Any],
    kwargs: Dict[str, Any],
) -> Dict[str, Any]:
    """Translate artifact-centric scope into repository filter kwargs."""
    result = dict(kwargs)
    artifact_category = scope.get("artifact_category")

    if scope.get("scope") == "bookmarked":
        result["bookmark_flag"] = True
        return result

    if scope.get("timeline_linked"):
        result["timeline_linked"] = True
        return result

    if scope.get("status_flags"):
        flags = scope["status_flags"]
        if "deleted" in flags and "recovered" in flags:
            result["deleted_or_recovered"] = True
        elif "deleted" in flags:
            result["deleted_flag"] = True
        elif "recovered" in flags:
            result["recovered_flag"] = True

    if scope.get("category"):
        result["category"] = scope["category"]
    if scope.get("category_prefix"):
        result["category_prefix"] = scope["category_prefix"]
    if scope.get("category_in"):
        result["category_in"] = scope["category_in"]

    if artifact_category in _MEDIA_CATEGORY_FILTERS:
        _apply_media_type_filters(result, artifact_category, scope)
        return result

    if artifact_category == "messages":
        result["category_prefix_in"] = ["WhatsApp", "Telegram", "Signal", "Messenger", "Instagram", "SMS"]
        return result
    if artifact_category == "calls":
        result["category_in"] = ["Call Logs"]
        return result
    if artifact_category == "contacts":
        result["category_in"] = ["Contacts"]
        return result
    if artifact_category == "email":
        result["path_contains"] = "mail"
        return result
    if artifact_category == "browser":
        result["category_prefix"] = "Browser"
        return result
    if artifact_category == "locations":
        result["path_contains"] = "location"
        return result
    if artifact_category == "applications":
        result["category"] = "Applications"
        result["extension_in"] = ["apk", "apks", "xapk"]
        return result
    if artifact_category == "system":
        result["category_prefix_in"] = ["Device", "Logs", "Accounts", "Hashes"]
        return result
    if artifact_category == "deleted":
        if not any(result.get(key) for key in ("deleted_or_recovered", "deleted_flag", "recovered_flag")):
            result["deleted_or_recovered"] = True
        if scope.get("extension_in"):
            result["extension_in"] = list(scope["extension_in"])
        return result

    if any(result.get(key) for key in ("deleted_or_recovered", "deleted_flag", "recovered_flag")):
        return result

    return result


def dashboard_stat_cards(
    *,
    category_counts: Dict[str, int],
    total_count: int,
    bookmarked_count: int,
    deleted_count: int = 0,
    recovered_count: int = 0,
) -> List[Dict[str, Any]]:
    """Build top-dashboard statistic cards."""
    cards = [
        ("messages", "Messages", "💬"),
        ("calls", "Calls", "📞"),
        ("images", "Images", "🖼"),
        ("videos", "Videos", "🎥"),
        ("documents", "Documents", "📄"),
        ("applications", "Applications", "📱"),
        ("browser", "Browser", "🌐"),
        ("contacts", "Contacts", "👥"),
        ("deleted", "Deleted", "🗑"),
        ("bookmarks", "Bookmarked", "⭐"),
    ]
    payload: List[Dict[str, Any]] = []
    for key, label, icon in cards:
        if key == "bookmarks":
            count = bookmarked_count
        elif key == "deleted":
            count = deleted_count
        else:
            count = count_for_investigation_category(
                key,
                category_counts=category_counts,
                total_count=total_count,
                bookmarked_count=bookmarked_count,
                deleted_count=deleted_count,
                recovered_count=recovered_count,
            )
        payload.append({"key": key, "label": label, "icon": icon, "count": count})
    return payload
