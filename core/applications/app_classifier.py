"""Functional categorization for installed Android applications."""

from __future__ import annotations

import re
from typing import Dict, Optional, Tuple

from core.applications.known_apps import known_app

FUNCTIONAL_CATEGORIES: Dict[str, str] = {
    "messaging": "Messaging",
    "call": "Call / Dialer",
    "video_player": "Video Player",
    "image_viewer": "Image Viewer",
    "browser": "Browser",
    "social_media": "Social Media",
    "email": "Email",
    "music": "Music / Audio",
    "camera": "Camera",
    "gaming": "Gaming",
    "banking": "Banking / Finance",
    "shopping": "Shopping",
    "maps": "Maps / Navigation",
    "productivity": "Productivity",
    "security": "Security / VPN",
    "file_manager": "File Manager",
    "utilities": "Utilities",
    "system": "System",
    "other": "Other",
}

_KEYWORD_RULES: Tuple[Tuple[str, ...], str] = (
    (("whatsapp", "telegram", "signal", "messenger", "discord", "wechat", "viber", "imo", "sms", "mms", "chat"), "messaging"),
    (("dialer", "incall", "phone", "contacts", "caller", "truecaller"), "call"),
    (("youtube", "netflix", "primevideo", "hotstar", "vlc", "video", "player", "mx.", "jio"), "video_player"),
    (("gallery", "photos", "image", "picasa", "wallpaper"), "image_viewer"),
    (("chrome", "firefox", "browser", "opera", "brave", "edge", "webview"), "browser"),
    (("facebook", "instagram", "twitter", "snapchat", "tiktok", "linkedin", "reddit", "social"), "social_media"),
    (("gmail", "email", "outlook", "mail"), "email"),
    (("spotify", "music", "audio", "soundcloud", "gaana", "wynk"), "music"),
    (("camera", "camscanner", "scan"), "camera"),
    (("game", "gaming", "pubg", "cod.", "minecraft"), "gaming"),
    (("bank", "paytm", "phonepe", "gpay", "wallet", "finance", "upi"), "banking"),
    (("amazon", "flipkart", "shop", "store", "myntra", "ebay"), "shopping"),
    (("maps", "navigation", "gps", "waze"), "maps"),
    (("vpn", "antivirus", "security", "authenticator", "password"), "security"),
    (("files", "filemanager", "documentsui", "download"), "file_manager"),
    (("notes", "office", "docs", "calendar", "drive", "productivity", "adobe"), "productivity"),
    (("bluetooth", "settings", "systemui", "framework", "android.", "com.android."), "system"),
)


def classify_package(package_name: str, *, system_app: bool = False) -> str:
    """Return a functional category key for ``package_name``."""
    known = known_app(package_name)
    if known:
        return known[1]

    lowered = package_name.lower()
    for keywords, category in _KEYWORD_RULES:
        if any(keyword in lowered for keyword in keywords):
            return category

    if system_app or lowered.startswith(("android", "com.android.", "com.google.android.")):
        return "system"
    return "other"


def category_label(category_key: str) -> str:
    return FUNCTIONAL_CATEGORIES.get(category_key, category_key.replace("_", " ").title())


def humanize_package_name(package_name: str) -> str:
    """Build a readable fallback name from a package identifier."""
    known = known_app(package_name)
    if known:
        return known[0]

    if package_name == "android":
        return "Android System"

    parts = [part for part in package_name.split(".") if part]
    skip = {
        "com",
        "org",
        "net",
        "io",
        "android",
        "app",
        "mobile",
        "service",
        "apps",
        "application",
    }
    meaningful = [part for part in parts if part.lower() not in skip]
    if not meaningful:
        meaningful = parts[-1:]

    if len(meaningful) >= 2:
        candidate = f"{meaningful[-2]} {meaningful[-1]}"
    else:
        candidate = meaningful[-1]

    candidate = re.sub(r"[_\-]+", " ", candidate)
    return candidate.title()
