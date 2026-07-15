"""Evidence Viewer constants and category tree structure."""

from __future__ import annotations

from typing import Dict, List, Tuple

from core.evidence.classifier import EvidenceExtensions

# Application filter -> category prefix in evidence.category
APPLICATION_PREFIXES: Dict[str, str] = {
    "WhatsApp": "WhatsApp",
    "Telegram": "Telegram",
    "Signal": "Signal",
    "Messenger": "Messenger",
    "Instagram": "Instagram",
    "Browser": "Browser",
    "System": "Device",
}

# Generic media/document categories (top-level tree nodes)
GENERIC_CATEGORIES: Tuple[str, ...] = (
    "Downloads",
    "Images",
    "Videos",
    "Audio",
    "Documents",
)

# Subcategories under each messaging application
MESSAGING_SUBCATEGORIES: Tuple[str, ...] = (
    "Chats",
    "Images",
    "Videos",
    "Audio",
    "Documents",
    "Databases",
    "Backups",
    "Preferences",
)

MESSAGING_APPLICATIONS: Tuple[str, ...] = (
    "WhatsApp",
    "Telegram",
    "Signal",
    "Messenger",
    "Instagram",
)

FILE_TYPE_GROUPS: Dict[str, Tuple[str, ...]] = {
    "Images": tuple(sorted(EvidenceExtensions.IMAGE)),
    "Video": tuple(sorted(EvidenceExtensions.VIDEO)),
    "Audio": tuple(sorted(EvidenceExtensions.AUDIO)),
    "Document": tuple(sorted(EvidenceExtensions.DOCUMENT | EvidenceExtensions.TEXT)),
    "Database": tuple(sorted(EvidenceExtensions.DATABASE)),
    "Log": ("log", "txt"),
}

CATEGORY_FILTER_OPTIONS: Tuple[str, ...] = (
    "All Categories",
    "Images",
    "Video",
    "Audio",
    "Document",
    "Database",
    "Backup",
    "Log",
    "Preferences",
    "Recovered",
    "Deleted",
    "Bookmarks",
)

ACQUISITION_SOURCE_OPTIONS: Tuple[str, ...] = (
    "All Sources",
    "Connector",
    "ADB",
    "Import",
    "Manual",
)

WHATSAPP_FILTER_OPTIONS: Tuple[str, ...] = (
    "All WhatsApp",
    "Only Attachments",
    "Only Profile Photos",
    "Only Voice Notes",
    "Only Status",
    "Only Databases",
    "Only Backups",
    "Only Chat Media",
)

TABLE_COLUMNS: List[Tuple[str, str]] = [
    ("thumbnail", "Thumbnail"),
    ("filename", "Filename"),
    ("application", "Application"),
    ("category", "Category"),
    ("size", "Size"),
    ("created", "Created"),
    ("modified", "Modified"),
    ("evidence_id", "Evidence ID"),
    ("sha256", "SHA256"),
    ("status", "Status"),
    ("parser_ready", "Parser Ready"),
]

SORT_FIELD_COLUMNS = {
    "Filename": "filename",
    "Size": "size",
    "Created": "created_time",
    "Modified": "modified_time",
    "Acquired": "acquired_time",
    "Category": "category",
    "Application": "category",
    "Evidence ID": "id",
}

CHUNK_SIZE = 250
THUMBNAIL_SIZE = 48
DEBOUNCE_MS = 250
