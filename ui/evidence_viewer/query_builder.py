"""Qt-free query building for the Evidence Viewer."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.evidence.classifier import EvidenceClassifier
from ui.evidence_viewer.artifact_categories import apply_artifact_scope_to_query_kwargs
from ui.evidence_viewer.constants import (
    ACQUISITION_SOURCE_OPTIONS,
    APPLICATION_PREFIXES,
    CATEGORY_FILTER_OPTIONS,
    FILE_TYPE_GROUPS,
    SORT_FIELD_COLUMNS,
    WHATSAPP_FILTER_OPTIONS,
)


def classify_evidence_category(path: str, file_type: str) -> str:
    return EvidenceClassifier.classify_display_category(path, file_type)


def detect_file_kind(file_name_or_path) -> str:
    return EvidenceClassifier.detect_file_kind(file_name_or_path)


def resolve_evidence_file_path(
    record: Dict[str, Any],
    *,
    device_root: Optional[Path] = None,
) -> Path:
    """Resolve an on-disk evidence file from repository row fields."""
    candidates: List[Path] = []
    for key in ("destination_path", "path"):
        raw = str(record.get(key) or "").strip()
        if not raw:
            continue
        path = Path(raw)
        candidates.append(path)
        if device_root is not None:
            if not path.is_absolute():
                candidates.append(device_root / raw)
                candidates.append(device_root / "evidence" / raw.lstrip("/\\"))
            else:
                try:
                    rel = path.relative_to(device_root)
                    candidates.append(device_root / rel)
                except ValueError:
                    pass

    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate)
        if key in seen:
            continue
        seen.add(key)
        if candidate.is_file():
            return candidate
    return candidates[0] if candidates else Path()


def preview_kind_for_record(record: Dict[str, Any], path: Path) -> str:
    """Best-effort preview renderer key: image, video, audio, database, text, document."""
    mime_type = str(record.get("mime_type") or "").lower()
    if mime_type.startswith("image/"):
        return "image"
    if mime_type.startswith("video/"):
        return "video"
    if mime_type.startswith("audio/"):
        return "audio"

    kind = str(detect_file_kind(path)).lower()
    if kind in {"image", "video", "audio", "database", "text"}:
        return kind
    if path.is_file():
        try:
            header = path.read_bytes()[:16]
        except OSError:
            return kind or "document"
        if header.startswith(b"\xff\xd8\xff") or header.startswith(b"\x89PNG") or header.startswith(b"GIF8"):
            return "image"
        if len(header) >= 8 and header[4:8] == b"ftyp":
            return "video"
        if header.startswith(b"OggS") or header.startswith(b"ID3") or header.startswith(b"RIFF"):
            return "audio"
    if kind == "document" and path.suffix.lower() in {".txt", ".log", ".json", ".xml", ".csv", ".html", ".htm"}:
        return "text"
    return kind or "document"


def format_json_text(text: str) -> str:
    try:
        payload = json.loads(text)
        return json.dumps(payload, indent=2)
    except Exception:
        return text


def format_file_size(size_bytes: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    size = float(size_bytes)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def short_hash(value: str, length: int = 12) -> str:
    text = (value or "").strip()
    if len(text) <= length:
        return text
    return f"{text[:length]}…"


def resolve_application_label(category: str) -> str:
    category = category or ""
    for app, prefix in APPLICATION_PREFIXES.items():
        if category.startswith(prefix):
            return app
    if "Browser" in category:
        return "Browser"
    if category in {"Downloads", "Images", "Videos", "Audio", "Documents"}:
        return "System"
    return "Other"


def infer_parser_ready(record: Dict[str, Any]) -> bool:
    ext = (record.get("extension") or "").lower()
    filename = (record.get("filename") or "").lower()
    if ext not in {"db", "sqlite", "sqlite3", "db3", "sql"}:
        return False
    if "crypt" in filename or filename.endswith(".enc"):
        return False
    integrity = (record.get("integrity_status") or "").lower()
    return integrity in {"", "verified"}


def resolve_date_range(date_filter: str, now: Optional[datetime] = None) -> Tuple[Optional[str], Optional[str]]:
    now = now or datetime.now()
    if date_filter == "Today":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif date_filter == "Last 7 Days":
        start = now - timedelta(days=7)
    elif date_filter == "Last 30 Days":
        start = now - timedelta(days=30)
    elif date_filter == "Last 90 Days":
        start = now - timedelta(days=90)
    else:
        return None, None
    return start.strftime("%Y-%m-%d %H:%M:%S"), None


def resolve_sort_order_by(sort_field: str, sort_order: str) -> str:
    column = SORT_FIELD_COLUMNS.get(sort_field, "acquired_time")
    direction = "DESC" if sort_order == "Descending" else "ASC"
    return f"{column} {direction}"


def _apply_file_type_group(kwargs: Dict[str, Any], file_type: str) -> None:
    if not file_type or file_type == "All File Types":
        return
    extensions = FILE_TYPE_GROUPS.get(file_type)
    if extensions:
        kwargs["extension_in"] = list(extensions)


def _deleted_all_types_scope(scope: Optional[Dict[str, Any]]) -> bool:
    """True when the Deleted hub shows every file type (not a typed sub-source)."""
    scope = scope or {}
    if scope.get("artifact_category") != "deleted":
        return False
    return not scope.get("extension_in")


def _apply_category_filter(kwargs: Dict[str, Any], category_filter: str) -> None:
    if not category_filter or category_filter == "All Categories":
        return
    if category_filter == "Bookmarks":
        kwargs["bookmark_flag"] = True
        return
    if category_filter == "Recovered":
        kwargs["recovered_flag"] = True
        return
    if category_filter == "Deleted":
        kwargs["deleted_flag"] = True
        return
    if category_filter in FILE_TYPE_GROUPS:
        _apply_file_type_group(kwargs, category_filter)
        return
    if category_filter == "Backup":
        kwargs["path_contains"] = "backup"
        return
    if category_filter == "Log":
        kwargs["extension_in"] = ["log", "txt"]
        return
    if category_filter == "Preferences":
        kwargs["path_contains"] = "preferences"
        return
    kwargs["category"] = category_filter


def _apply_whatsapp_filter(kwargs: Dict[str, Any], whatsapp_filter: str) -> None:
    if not whatsapp_filter or whatsapp_filter == "All WhatsApp":
        return
    kwargs.setdefault("category_prefix", "WhatsApp")
    mapping = {
        "Only Attachments": ["WhatsApp Images", "WhatsApp Videos", "WhatsApp Audio", "WhatsApp Documents"],
        "Only Chat Media": ["WhatsApp Images", "WhatsApp Videos", "WhatsApp Audio"],
        "Only Databases": ["WhatsApp Databases"],
        "Only Backups": None,
        "Only Profile Photos": None,
        "Only Voice Notes": None,
        "Only Status": None,
    }
    if whatsapp_filter == "Only Backups":
        kwargs["path_contains"] = "backup"
        return
    if whatsapp_filter == "Only Profile Photos":
        kwargs["path_contains"] = "profile"
        return
    if whatsapp_filter == "Only Voice Notes":
        kwargs["category_in"] = ["WhatsApp Audio"]
        kwargs["path_contains"] = "ptt"
        return
    if whatsapp_filter == "Only Status":
        kwargs["path_contains"] = "status"
        return
    categories = mapping.get(whatsapp_filter)
    if categories:
        kwargs["category_in"] = categories


def build_evidence_query_kwargs(
    search_text: str = "",
    category_filter: str = "All Categories",
    scope: Optional[Dict[str, Any]] = None,
    extension_filter: str = "All Extensions",
    hash_filter: str = "",
    date_filter: str = "All Dates",
    application_filter: str = "All Applications",
    file_type_filter: str = "All File Types",
    status_filter: str = "All Status",
    acquisition_source: str = "All Sources",
    whatsapp_filter: str = "All WhatsApp",
    timeline_linked: Optional[bool] = None,
    conversation_linked: Optional[bool] = None,
    parser_ready: Optional[bool] = None,
    hash_verified: Optional[bool] = None,
    bookmarked: Optional[bool] = None,
    recovered: Optional[bool] = None,
    deleted: Optional[bool] = None,
    min_size: Optional[int] = None,
    max_size: Optional[int] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {}

    search_text = (search_text or "").strip()
    if search_text:
        kwargs["query"] = search_text

    scope = scope or {"scope": "all"}
    if scope.get("scope") == "category":
        if scope.get("category"):
            kwargs["category"] = scope["category"]
        elif scope.get("category_prefix"):
            kwargs["category_prefix"] = scope["category_prefix"]
        elif scope.get("category_in"):
            kwargs["category_in"] = scope["category_in"]
        if scope.get("artifact_category"):
            kwargs = apply_artifact_scope_to_query_kwargs(scope, kwargs)
    elif scope.get("scope") == "bookmarked":
        kwargs["bookmark_flag"] = True
    elif scope.get("scope") == "artifact_category":
        kwargs = apply_artifact_scope_to_query_kwargs(scope, kwargs)

    if _deleted_all_types_scope(scope):
        # Avoid leftover Images/Video toolbar filters narrowing deleted results to one media type.
        if category_filter in ("All Categories", "Deleted", "Recovered", "Bookmarks"):
            _apply_category_filter(kwargs, category_filter)
        if file_type_filter and file_type_filter != "All File Types":
            _apply_file_type_group(kwargs, file_type_filter)
    else:
        _apply_category_filter(kwargs, category_filter)
        _apply_file_type_group(kwargs, file_type_filter)

    if extension_filter and extension_filter != "All Extensions":
        kwargs["extension"] = extension_filter.lstrip(".")

    hash_filter = (hash_filter or "").strip()
    if hash_filter:
        kwargs["hash_query"] = hash_filter

    date_from, date_to = resolve_date_range(date_filter, now=now)
    if date_from is not None or date_to is not None:
        kwargs["date_column"] = "acquired_time"
        if date_from is not None:
            kwargs["date_from"] = date_from
        if date_to is not None:
            kwargs["date_to"] = date_to

    if application_filter and application_filter != "All Applications":
        prefix = APPLICATION_PREFIXES.get(application_filter)
        if prefix:
            kwargs["category_prefix"] = prefix

    if status_filter and status_filter != "All Status":
        if status_filter == "Bookmarked":
            kwargs["bookmark_flag"] = True
        elif status_filter == "Recovered":
            kwargs["recovered_flag"] = True
        elif status_filter == "Deleted":
            kwargs["deleted_flag"] = True
        elif status_filter == "Parser Ready":
            kwargs["parser_ready"] = True
        elif status_filter == "Hash Verified":
            kwargs["integrity_status"] = "verified"

    if acquisition_source and acquisition_source in ACQUISITION_SOURCE_OPTIONS and acquisition_source != "All Sources":
        kwargs["acquisition_source"] = acquisition_source.lower()

    _apply_whatsapp_filter(kwargs, whatsapp_filter)

    if timeline_linked is not None:
        kwargs["timeline_linked"] = timeline_linked
    if conversation_linked is not None:
        kwargs["conversation_linked"] = conversation_linked
    if parser_ready is not None:
        kwargs["parser_ready"] = parser_ready
    if hash_verified:
        kwargs["integrity_status"] = "verified"
    if bookmarked:
        kwargs["bookmark_flag"] = True
    if recovered:
        kwargs["recovered_flag"] = True
    if deleted:
        kwargs["deleted_flag"] = True
    if min_size is not None:
        kwargs["min_size"] = min_size
    if max_size is not None:
        kwargs["max_size"] = max_size

    return kwargs


def scope_label(scope: Optional[Dict[str, Any]]) -> str:
    scope = scope or {"scope": "all"}
    if scope.get("scope") == "category":
        return f" in {scope.get('category') or scope.get('category_prefix') or 'selection'}"
    if scope.get("scope") == "bookmarked":
        return " (bookmarked)"
    return ""


def format_status_text(record: Dict[str, Any]) -> str:
    flags = []
    if record.get("bookmark_flag"):
        flags.append("Bookmarked")
    if record.get("recovered_flag"):
        flags.append("Recovered")
    if record.get("deleted_flag"):
        flags.append("Deleted")
    integrity = record.get("integrity_status") or record.get("acquisition_status") or ""
    if integrity:
        flags.append(str(integrity))
    return ", ".join(flags) if flags else "Acquired"
