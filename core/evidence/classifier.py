"""Single source of truth for evidence file classification.

Previously, extension lists and categorization rules were duplicated
between ``core/extraction_manager.py`` (used to route pulled files into
evidence subfolders) and ``ui/evidence_viewer.py`` (used to label and
filter evidence in the UI). Both call sites now delegate to
:class:`EvidenceClassifier`, which owns the extension groupings exactly
once.

The classifier exposes three behaviors, preserved verbatim from the
original call sites so existing acquisition folder layouts and evidence
viewer labels do not change:

- :meth:`classify_artifact` -- (category, subcategory) used when pulling
  files from a device during acquisition.
- :meth:`classify_display_category` -- a single display category string
  used by the evidence viewer's tree/table/filters.
- :meth:`detect_file_kind` -- a coarse content kind used to pick a preview
  renderer (image / text / database / application / document).
"""

from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Tuple, Union

PathLike = Union[str, Path]


class EvidenceExtensions:
    """Canonical extension groupings shared by every classification mode."""

    IMAGE = frozenset({"jpg", "jpeg", "png", "webp", "gif", "bmp", "tif", "tiff", "heic", "heif"})
    VIDEO = frozenset({"mp4", "mov", "avi", "mkv", "m4v", "3gp", "webm"})
    AUDIO = frozenset({"mp3", "wav", "m4a", "aac", "flac", "ogg", "opus", "amr"})
    DOCUMENT = frozenset({"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "rtf", "odt", "ods", "odp"})
    TEXT = frozenset({"txt", "log", "json", "csv", "xml", "md", "html", "htm"})
    DATABASE = frozenset({"db", "sqlite", "sqlite3", "db3", "sql"})
    APK = frozenset({"apk", "apks", "xapk"})
    APPLICATION_EXTRA = frozenset({"ipa", "exe", "dll", "so", "jar", "deb", "rpm", "dmg"})

    @classmethod
    def application(cls) -> frozenset:
        return cls.APK | cls.APPLICATION_EXTRA


EVIDENCE_CATEGORIES = [
    "Applications",
    "Contacts",
    "Call Logs",
    "SMS",
    "Accounts",
    "Device Information",
    "Browser Artifacts",
    "WhatsApp Chats",
    "WhatsApp Images",
    "WhatsApp Videos",
    "WhatsApp Audio",
    "WhatsApp Documents",
    "WhatsApp Databases",
    "Images",
    "Videos",
    "Audio",
    "Documents",
    "Downloads",
    "Timeline",
    "Hashes",
    "Logs",
]


class EvidenceClassifier:
    """Categorizes evidence files for both storage layout and UI display."""

    extensions = EvidenceExtensions

    @staticmethod
    def _suffix(file_path: PathLike) -> str:
        return Path(file_path).suffix.lower().lstrip(".")

    @classmethod
    def classify_artifact(cls, source: str, file_path: PathLike) -> Tuple[str, str]:
        """Categorize a pulled artifact into ``(display_category, folder_subcategory)``.

        Used by the acquisition pipeline to decide which evidence subfolder
        a file pulled from the device should be copied into.
        """
        path = Path(file_path)
        path_text = str(path).lower()
        source_text = str(source).lower()
        suffix = cls._suffix(path)
        guessed_mime, _ = mimetypes.guess_type(str(path))
        mime = guessed_mime or ""
        ext = cls.extensions

        if "content://contacts" in source_text or "contacts" in source_text:
            return "Contacts", "contacts"
        if "pm list packages" in source_text or suffix in ext.APK:
            return "Applications", "applications"
        if "device_info" in path_text or "device_information" in path_text:
            return "Device Information", "device_information"
        if "whatsapp" in source_text or "com.whatsapp" in source_text or "whatsapp" in path_text:
            if "whatsapp_chats" in path_text or "/chats/" in path_text:
                return "WhatsApp Chats", "whatsapp_chats"
            if suffix in ext.IMAGE or mime.startswith("image/"):
                return "WhatsApp Images", "whatsapp_images"
            if suffix in ext.VIDEO or mime.startswith("video/"):
                return "WhatsApp Videos", "whatsapp_videos"
            if suffix in ext.AUDIO or mime.startswith("audio/"):
                return "WhatsApp Audio", "whatsapp_audio"
            if suffix in ext.DATABASE:
                return "WhatsApp Databases", "whatsapp_databases"
            return "WhatsApp Documents", "whatsapp_documents"
        if (
            "telegram" in source_text
            or "org.telegram.messenger" in source_text
            or "org.thunderdog.challegram" in source_text
            or "telegram" in path_text
        ):
            if suffix in ext.IMAGE or mime.startswith("image/"):
                return "Telegram Images", "telegram_images"
            if suffix in ext.VIDEO or mime.startswith("video/"):
                return "Telegram Videos", "telegram_videos"
            if suffix in ext.AUDIO or mime.startswith("audio/"):
                return "Telegram Audio", "telegram_audio"
            if suffix in ext.DATABASE:
                return "Telegram Databases", "telegram_databases"
            return "Telegram Documents", "telegram_documents"
        if (
            "signal" in source_text
            or "org.thoughtcrime.securesms" in source_text
            or "org.signal.app" in source_text
            or "signal" in path_text
        ):
            if suffix in ext.IMAGE or mime.startswith("image/"):
                return "Signal Images", "signal_images"
            if suffix in ext.VIDEO or mime.startswith("video/"):
                return "Signal Videos", "signal_videos"
            if suffix in ext.AUDIO or mime.startswith("audio/"):
                return "Signal Audio", "signal_audio"
            if suffix in ext.DATABASE:
                return "Signal Databases", "signal_databases"
            return "Signal Documents", "signal_documents"
        if (
            "messenger" in source_text
            or "com.facebook.orca" in source_text
            or "com.facebook.lite" in source_text
            or "messenger" in path_text
        ):
            if suffix in ext.IMAGE or mime.startswith("image/"):
                return "Messenger Images", "messenger_images"
            if suffix in ext.VIDEO or mime.startswith("video/"):
                return "Messenger Videos", "messenger_videos"
            if suffix in ext.AUDIO or mime.startswith("audio/"):
                return "Messenger Audio", "messenger_audio"
            if suffix in ext.DATABASE:
                return "Messenger Databases", "messenger_databases"
            return "Messenger Documents", "messenger_documents"
        if (
            "instagram" in source_text
            or "com.instagram.android" in source_text
            or "com.instagram.lite" in source_text
            or "instagram" in path_text
        ):
            if suffix in ext.IMAGE or mime.startswith("image/"):
                return "Instagram Images", "instagram_images"
            if suffix in ext.VIDEO or mime.startswith("video/"):
                return "Instagram Videos", "instagram_videos"
            if suffix in ext.AUDIO or mime.startswith("audio/"):
                return "Instagram Audio", "instagram_audio"
            if suffix in ext.DATABASE:
                return "Instagram Databases", "instagram_databases"
            return "Instagram Documents", "instagram_documents"
        if (
            "browser" in source_text
            or "com.android.chrome" in source_text
            or "com.microsoft.emmx" in source_text
            or "com.brave.browser" in source_text
            or "com.sec.android.app.sbrowser" in source_text
            or "org.mozilla.firefox" in source_text
            or "com.opera.browser" in source_text
            or "com.vivaldi.browser" in source_text
            or "chrome_" in path_text
            or "edge_" in path_text
            or "firefox_" in path_text
            or "brave_" in path_text
            or "samsung_internet_" in path_text
            or "browser_artifacts" in path_text
        ):
            if suffix in ext.DATABASE or "history" in path_text or "cookies" in path_text or "places.sqlite" in path_text:
                return "Browser Databases", "browser_artifacts"
            if "cache" in path_text:
                return "Browser Cache", "browser_artifacts"
            return "Browser Artifacts", "browser_artifacts"
        if suffix in ext.IMAGE or mime.startswith("image/"):
            return "Images", "images"
        if suffix in ext.VIDEO or mime.startswith("video/"):
            return "Videos", "videos"
        if suffix in ext.AUDIO or mime.startswith("audio/"):
            return "Audio", "audio"
        if suffix in ext.DATABASE or mime.startswith("application/x-sqlite"):
            return "Databases", "databases"
        if suffix in ext.DOCUMENT or suffix in ext.TEXT or mime.startswith("text/") or mime.startswith("application/pdf"):
            return "Documents", "documents"
        if "download" in source_text or "download" in path_text:
            return "Downloads", "downloads"
        return "Documents", "documents"

    @classmethod
    def classify_display_category(cls, path: PathLike, file_type: str = "") -> str:
        """Categorize an evidence record into a single display category.

        Used by the evidence viewer for the category tree, table column,
        and category filter.
        """
        ext = cls.extensions
        suffix = (file_type or Path(str(path or "")).suffix.lower().lstrip(".")).lower()
        normalized_path = str(path or "").lower()

        if "whatsapp" in normalized_path:
            if "whatsapp_chats" in normalized_path or "/chats/" in normalized_path:
                return "WhatsApp Chats"
            if suffix in ext.IMAGE:
                return "WhatsApp Images"
            if suffix in ext.VIDEO:
                return "WhatsApp Videos"
            if suffix in ext.AUDIO:
                return "WhatsApp Audio"
            if suffix in ext.DATABASE:
                return "WhatsApp Databases"
            return "WhatsApp Documents"
        if "telegram" in normalized_path:
            if suffix in ext.IMAGE:
                return "Telegram Images"
            if suffix in ext.VIDEO:
                return "Telegram Videos"
            if suffix in ext.AUDIO:
                return "Telegram Audio"
            if suffix in ext.DATABASE:
                return "Telegram Databases"
            return "Telegram Documents"
        if "signal" in normalized_path:
            if suffix in ext.IMAGE:
                return "Signal Images"
            if suffix in ext.VIDEO:
                return "Signal Videos"
            if suffix in ext.AUDIO:
                return "Signal Audio"
            if suffix in ext.DATABASE:
                return "Signal Databases"
            return "Signal Documents"
        if "messenger" in normalized_path:
            if suffix in ext.IMAGE:
                return "Messenger Images"
            if suffix in ext.VIDEO:
                return "Messenger Videos"
            if suffix in ext.AUDIO:
                return "Messenger Audio"
            if suffix in ext.DATABASE:
                return "Messenger Databases"
            return "Messenger Documents"
        if "instagram" in normalized_path:
            if suffix in ext.IMAGE:
                return "Instagram Images"
            if suffix in ext.VIDEO:
                return "Instagram Videos"
            if suffix in ext.AUDIO:
                return "Instagram Audio"
            if suffix in ext.DATABASE:
                return "Instagram Databases"
            return "Instagram Documents"
        if any(token in normalized_path for token in ("browser_artifacts", "chrome_", "edge_", "firefox_", "brave_", "samsung_internet_")):
            if suffix in ext.DATABASE:
                return "Browser Databases"
            if "cache" in normalized_path:
                return "Browser Cache"
            return "Browser Artifacts"
        if "contact" in normalized_path:
            return "Contacts"
        if "device" in normalized_path or "device_information" in normalized_path:
            return "Device Information"
        if "download" in normalized_path:
            return "Downloads"
        if suffix in ext.IMAGE:
            return "Images"
        if suffix in ext.VIDEO:
            return "Videos"
        if suffix in ext.AUDIO:
            return "Audio"
        if suffix in ext.DATABASE:
            return "Databases"
        if suffix in ext.APK:
            return "Applications"
        if suffix in ext.DOCUMENT or suffix in ext.TEXT:
            return "Documents"
        return "Documents"

    @classmethod
    def detect_file_kind(cls, file_name_or_path: PathLike) -> str:
        """Return a coarse content kind used to select a preview renderer."""
        suffix = cls._suffix(file_name_or_path)
        ext = cls.extensions
        if suffix in ext.IMAGE:
            return "Image"
        if suffix in ext.VIDEO:
            return "Video"
        if suffix in ext.AUDIO:
            return "Audio"
        if suffix in ext.DATABASE:
            return "Database"
        if suffix in ext.TEXT:
            return "Text"
        if suffix in ext.application():
            return "Application"
        return "Document"
