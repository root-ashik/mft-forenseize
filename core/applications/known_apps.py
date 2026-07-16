"""Known Android packages with human-readable labels and default categories."""

from __future__ import annotations

from typing import Dict, Optional, Tuple

# package_name -> (display_name, functional_category)
_KNOWN: Dict[str, Tuple[str, str]] = {}


def _register(package_name: str, display_name: str, category: str) -> None:
    _KNOWN[package_name] = (display_name, category)


def _load_config_packages() -> None:
    try:
        from core.messaging.whatsapp_config import WHATSAPP_PACKAGES

        for cfg in WHATSAPP_PACKAGES.values():
            _register(cfg.package_name, cfg.display_name, "messaging")
    except Exception:
        pass
    try:
        from core.messaging.telegram_config import TELEGRAM_PACKAGES

        for cfg in TELEGRAM_PACKAGES.values():
            _register(cfg.package_name, cfg.display_name, "messaging")
    except Exception:
        pass
    try:
        from core.messaging.messenger_config import MESSENGER_PACKAGES

        for cfg in MESSENGER_PACKAGES.values():
            _register(cfg.package_name, cfg.display_name, "messaging")
    except Exception:
        pass
    try:
        from core.messaging.signal_config import SIGNAL_PACKAGES

        for cfg in SIGNAL_PACKAGES.values():
            _register(cfg.package_name, cfg.display_name, "messaging")
    except Exception:
        pass
    try:
        from core.messaging.instagram_config import INSTAGRAM_PACKAGES

        for cfg in INSTAGRAM_PACKAGES.values():
            _register(cfg.package_name, cfg.display_name, "social_media")
    except Exception:
        pass
    try:
        from core.browser.chromium_config import CHROMIUM_PACKAGES

        for cfg in CHROMIUM_PACKAGES.values():
            _register(cfg.package_name, cfg.display_name, "browser")
    except Exception:
        pass
    try:
        from core.browser.firefox_config import FIREFOX_PACKAGES

        for cfg in FIREFOX_PACKAGES.values():
            _register(cfg.package_name, cfg.display_name, "browser")
    except Exception:
        pass


# Common packages beyond framework configs
_STATIC_KNOWN: Dict[str, Tuple[str, str]] = {
    "android": ("Android System", "system"),
    "com.android.systemui": ("System UI", "system"),
    "com.android.settings": ("Settings", "system"),
    "com.android.phone": ("Phone", "call"),
    "com.android.dialer": ("Phone", "call"),
    "com.android.contacts": ("Contacts", "call"),
    "com.android.mms": ("Messages", "messaging"),
    "com.android.messaging": ("Messages", "messaging"),
    "com.google.android.apps.messaging": ("Google Messages", "messaging"),
    "com.google.android.gm": ("Gmail", "email"),
    "com.android.email": ("Email", "email"),
    "com.android.camera": ("Camera", "camera"),
    "com.android.camera2": ("Camera", "camera"),
    "com.android.gallery3d": ("Gallery", "image_viewer"),
    "com.google.android.apps.photos": ("Google Photos", "image_viewer"),
    "com.android.documentsui": ("Files", "file_manager"),
    "com.google.android.youtube": ("YouTube", "video_player"),
    "com.netflix.mediaclient": ("Netflix", "video_player"),
    "org.videolan.vlc": ("VLC", "video_player"),
    "com.spotify.music": ("Spotify", "music"),
    "com.google.android.apps.maps": ("Google Maps", "maps"),
    "com.google.android.apps.nbu.files": ("Files", "file_manager"),
    "com.facebook.katana": ("Facebook", "social_media"),
    "com.twitter.android": ("X (Twitter)", "social_media"),
    "com.snapchat.android": ("Snapchat", "social_media"),
    "com.discord": ("Discord", "messaging"),
    "com.skype.raider": ("Skype", "call"),
    "com.google.android.dialer": ("Phone", "call"),
    "com.samsung.android.dialer": ("Phone", "call"),
    "com.samsung.android.messaging": ("Messages", "messaging"),
    "com.sec.android.gallery3d": ("Gallery", "image_viewer"),
    "com.samsung.android.app.contacts": ("Contacts", "call"),
    "com.amazon.appmanager": ("Amazon App Manager", "utilities"),
    "com.adobe.scan.android": ("Adobe Scan", "productivity"),
    "com.android.bluetooth": ("Bluetooth", "system"),
    "com.android.vending": ("Google Play Store", "utilities"),
    "com.google.android.gms": ("Google Play Services", "system"),
    "com.google.android.gsf": ("Google Services Framework", "system"),
}


def known_app(package_name: str) -> Optional[Tuple[str, str]]:
    """Return ``(display_name, category)`` for a known package, if available."""
    if not _KNOWN:
        _KNOWN.update(_STATIC_KNOWN)
        _load_config_packages()
    return _KNOWN.get(package_name)
