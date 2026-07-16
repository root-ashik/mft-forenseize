"""Application metadata helpers for installed-app analysis."""

from core.applications.app_classifier import (
    FUNCTIONAL_CATEGORIES,
    category_label,
    classify_package,
    humanize_package_name,
)
from core.applications.app_icons import default_android_icon_path, icon_cache_path, resolve_icon_path
from core.applications.app_labels import load_label_sources, parse_dumpsys_labels, resolve_app_label
from core.applications.known_apps import known_app

__all__ = [
    "FUNCTIONAL_CATEGORIES",
    "category_label",
    "classify_package",
    "humanize_package_name",
    "default_android_icon_path",
    "icon_cache_path",
    "resolve_icon_path",
    "load_label_sources",
    "parse_dumpsys_labels",
    "resolve_app_label",
    "known_app",
]
