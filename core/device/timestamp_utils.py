"""Normalize Android epoch timestamps for display."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Union


def epoch_to_seconds(value: Union[str, int, float, None]) -> float | None:
    """Convert Android date fields (seconds, ms, or µs) to Unix seconds."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.upper() == "NULL":
        return None
    try:
        number = float(text)
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None

    # Nanoseconds (rare)
    if number >= 10**17:
        return number / 1_000_000_000
    # Microseconds
    if number >= 10**14:
        return number / 1_000_000
    # Milliseconds (standard Android content-provider dates)
    if number >= 10**12:
        return number / 1000
    # Seconds
    if number >= 10**9:
        return number
    # Very small values — treat as seconds (legacy rows)
    return number


def format_epoch_timestamp(value: Union[str, int, float, None], *, utc: bool = False) -> str:
    """Format epoch-like values as ``YYYY-MM-DD HH:MM:SS``."""
    if value is None:
        return "—"
    text = str(value).strip()
    if not text:
        return "—"
    # Already formatted timestamps from the database.
    if not text.isdigit() and len(text) >= 10 and text[4:5] == "-":
        return text

    seconds = epoch_to_seconds(value)
    if seconds is None:
        return text
    try:
        if utc:
            return datetime.utcfromtimestamp(seconds).strftime("%Y-%m-%d %H:%M:%S")
        return datetime.fromtimestamp(seconds).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return text
