"""Persist WhatsApp backup decryption keys per device case folder."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

_KEY_FILENAME = "whatsapp_backup_key.json"
_HEX_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")


def device_root_from_evidence(evidence_root: Path | str) -> Path:
    root = Path(evidence_root)
    if root.name == "evidence":
        return root.parent
    return root


def key_store_path(device_root: Path | str) -> Path:
    return Path(device_root) / _KEY_FILENAME


def save_hex_key(device_root: Path | str, hex_key: str) -> Path:
    normalized = hex_key.strip().lower()
    if not _HEX_PATTERN.match(normalized):
        raise ValueError("WhatsApp E2E backup key must be exactly 64 hexadecimal characters.")
    path = key_store_path(device_root)
    payload = {"hex_key": normalized, "source": "user_provided"}
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def load_hex_key(device_root: Path | str) -> Optional[str]:
    path = key_store_path(device_root)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    hex_key = str(payload.get("hex_key") or "").strip().lower()
    return hex_key if _HEX_PATTERN.match(hex_key) else None


def clear_hex_key(device_root: Path | str) -> None:
    path = key_store_path(device_root)
    if path.exists():
        path.unlink()
