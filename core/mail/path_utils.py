"""Filesystem-safe path helpers for mail evidence staging."""

from __future__ import annotations

import re

_WIN_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_filename(name: str, *, max_length: int = 180, fallback: str = "unnamed") -> str:
    """Return a string safe to use as a single filename segment on Windows."""
    cleaned = _WIN_INVALID.sub("_", str(name or ""))
    cleaned = cleaned.strip(" .")
    if not cleaned:
        cleaned = fallback
    return cleaned[:max_length]
