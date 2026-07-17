"""Known Android locations that may retain deleted or recoverable files."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, List, Tuple


@dataclass(frozen=True)
class RecoveryLocation:
    relative_path: str
    source_key: str
    label: str
    scan_orphans: bool = False


# Trash, lost-and-found, thumbnail caches, and app-specific recycle bins.
RECOVERY_LOCATIONS: Tuple[RecoveryLocation, ...] = (
    RecoveryLocation("LOST.DIR", "lost_dir", "LOST.DIR (filesystem recovery)"),
    RecoveryLocation(".Trash", "trash", "Hidden Trash (.Trash)"),
    RecoveryLocation(".trash", "trash", "Hidden Trash (.trash)"),
    RecoveryLocation("Trash", "trash", "Trash folder"),
    RecoveryLocation("Download/.Trash", "download_trash", "Downloads Trash"),
    RecoveryLocation("Download/.trash", "download_trash", "Downloads Trash"),
    RecoveryLocation("Downloads/.Trash", "download_trash", "Downloads Trash"),
    RecoveryLocation("DCIM/.thumbnails", "thumbnails", "DCIM Thumbnails"),
    RecoveryLocation("DCIM/.trashed", "dcim_trash", "DCIM Trashed"),
    RecoveryLocation("Pictures/.thumbnails", "thumbnails", "Pictures Thumbnails"),
    RecoveryLocation("Pictures/.trashed", "pictures_trash", "Pictures Trashed"),
    RecoveryLocation("Movies/.thumbnails", "thumbnails", "Movies Thumbnails"),
    RecoveryLocation("Android/data/com.google.android.apps.photos/files/trash", "google_photos_trash", "Google Photos Trash"),
    RecoveryLocation("Android/media/com.google.android.apps.photos/trash", "google_photos_trash", "Google Photos Trash"),
    RecoveryLocation("Android/media/com.whatsapp/WhatsApp/.Trash", "whatsapp_trash", "WhatsApp Trash"),
    RecoveryLocation("Android/media/com.whatsapp/WhatsApp/Media/.Statuses", "whatsapp_status", "WhatsApp Status Cache"),
    RecoveryLocation("Android/media/org.telegram.messenger/Telegram/.Trash", "telegram_trash", "Telegram Trash"),
    RecoveryLocation("Android/data/org.telegram.messenger/cache", "telegram_cache", "Telegram Cache", scan_orphans=True),
    RecoveryLocation("Android/data/org.thoughtcrime.securesms/cache", "signal_cache", "Signal Cache", scan_orphans=True),
    RecoveryLocation("Android/data/com.facebook.orca/cache", "messenger_cache", "Messenger Cache", scan_orphans=True),
    RecoveryLocation("Android/data/com.instagram.android/cache", "instagram_cache", "Instagram Cache", scan_orphans=True),
    RecoveryLocation(".recently_deleted", "recently_deleted", "Recently Deleted"),
    RecoveryLocation("MIUI/Gallery/cloud/trash", "miui_trash", "MIUI Gallery Trash"),
    RecoveryLocation("MIUI/Gallery/cloud/trashBin", "miui_trash", "MIUI Gallery Trash"),
    RecoveryLocation("Samsung/Gallery/trash", "samsung_trash", "Samsung Gallery Trash"),
    RecoveryLocation("Documents/.trash", "documents_trash", "Documents Trash"),
    RecoveryLocation("Music/.trash", "music_trash", "Music Trash"),
)

# Extensions commonly left behind by partial downloads, editors, or DB recovery.
ORPHAN_EXTENSIONS: Tuple[str, ...] = (
    "tmp",
    "temp",
    "bak",
    "old",
    "partial",
    "crdownload",
    "download",
    "wal",
    "shm",
    "journal",
    "db-journal",
    # Common recoverable media and document types found in trash/cache paths.
    "jpg",
    "jpeg",
    "png",
    "webp",
    "gif",
    "heic",
    "heif",
    "mp4",
    "mov",
    "mkv",
    "3gp",
    "m4v",
    "webm",
    "mp3",
    "m4a",
    "aac",
    "amr",
    "opus",
    "wav",
    "pdf",
    "doc",
    "docx",
    "xls",
    "xlsx",
    "ppt",
    "pptx",
    "zip",
    "rar",
    "7z",
    "db",
    "sqlite",
    "sqlite3",
)

# Roots to scan for orphan / partial files (relative to each storage volume).
ORPHAN_SCAN_ROOTS: Tuple[str, ...] = (
    "Download",
    "Downloads",
    "DCIM",
    "Pictures",
    "Movies",
    "Documents",
    "Music",
    "WhatsApp",
    "Android/media",
)


def iter_recovery_targets(storage_roots: List[str]) -> Iterator[Tuple[str, RecoveryLocation]]:
    """Yield ``(absolute_remote_path, location)`` for every probe target."""
    for storage_root in storage_roots:
        base = storage_root.rstrip("/")
        for location in RECOVERY_LOCATIONS:
            yield f"{base}/{location.relative_path}", location


def iter_orphan_scan_roots(storage_roots: List[str]) -> Iterator[str]:
    for storage_root in storage_roots:
        base = storage_root.rstrip("/")
        for relative in ORPHAN_SCAN_ROOTS:
            yield f"{base}/{relative}"
