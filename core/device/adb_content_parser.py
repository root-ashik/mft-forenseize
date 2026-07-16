"""Parse Android ``adb shell content query`` output into row dictionaries."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

_ROW_PREFIX_RE = re.compile(r"^Row:\s*\d+\s+")


def parse_content_query_rows(text: str) -> List[Dict[str, str]]:
    """Parse ``Row: 0 col=val, col2=val2`` lines from content provider output."""
    rows: List[Dict[str, str]] = []
    for line in (text or "").splitlines():
        stripped = line.strip()
        if not stripped.startswith("Row:"):
            continue
        payload = _ROW_PREFIX_RE.sub("", stripped)
        fields: Dict[str, str] = {}
        for part in payload.split(", "):
            if "=" not in part:
                continue
            key, value = part.split("=", 1)
            fields[key.strip()] = value.strip()
        if fields:
            rows.append(fields)
    return rows


def load_json_list(path: Path, key: str) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    items = payload.get(key, [])
    return items if isinstance(items, list) else []
