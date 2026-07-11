"""Chromium browser table aliases and constants."""

from __future__ import annotations

URL_TABLE_ALIASES = ("urls",)
VISIT_TABLE_ALIASES = ("visits",)
DOWNLOAD_TABLE_ALIASES = ("downloads",)
BOOKMARK_TABLE_ALIASES = ("bookmarks",)
SEARCH_TABLE_ALIASES = ("keyword_search_terms",)
COOKIE_TABLE_ALIASES = ("cookies",)
SESSION_TABLE_ALIASES = ("sessions",)
AUTOFILL_TABLE_ALIASES = ("autofill",)
EXTENSION_TABLE_ALIASES = ("extensions",)
TAB_TABLE_ALIASES = ("tabs",)
FAVICON_TABLE_ALIASES = ("favicons", "icon_mapping")
CACHE_TABLE_ALIASES = ("cache_index",)

DOWNLOAD_STATE_COMPLETED = 1
DOWNLOAD_STATE_IN_PROGRESS = 0
DOWNLOAD_STATE_INTERRUPTED = 2

TOP_SITES_TABLE_ALIASES = ("top_sites", "thumbnails")
BOOKMARK_PARENT_COLUMN = "parent"
