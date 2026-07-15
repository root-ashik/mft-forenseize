"""Resolve WhatsApp backup decryption keys from case evidence and stored settings."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Union

from core.messaging.whatsapp_backup_decrypt import KeyInput
from core.messaging.whatsapp_key_store import device_root_from_evidence, load_hex_key

KEY_FILENAMES = (
    "encrypted_backup.key",
    "key",
    "whatsapp_backup.key",
)


def find_key_files(evidence_root: Path | str) -> List[Path]:
    """Search acquired evidence for WhatsApp key files."""
    root = Path(evidence_root)
    if not root.exists():
        return []

    found: List[Path] = []
    seen: set[str] = set()
    search_roots = [
        root / "whatsapp_databases",
        root / "whatsapp_documents",
        root / "whatsapp_keys",
        root,
    ]
    for search_root in search_roots:
        if not search_root.exists():
            continue
        for name in KEY_FILENAMES:
            for candidate in search_root.rglob(name):
                resolved = str(candidate.resolve())
                if resolved not in seen and candidate.is_file() and candidate.stat().st_size > 0:
                    seen.add(resolved)
                    found.append(candidate)
    return found


def resolve_backup_key(
    evidence_root: Path | str,
    *,
    hex_key: Optional[str] = None,
) -> Optional[KeyInput]:
    """Return the best available decryption key for this device's evidence."""
    if hex_key:
        normalized = hex_key.strip()
        if len(normalized) == 64:
            return normalized

    device_root = device_root_from_evidence(evidence_root)
    stored = load_hex_key(device_root)
    if stored:
        return stored

    key_files = find_key_files(evidence_root)
    if key_files:
        return key_files[0]

    return None


def has_encrypted_backups(evidence_root: Path | str) -> bool:
    from core.messaging.whatsapp_backup_decrypt import is_msgstore_backup_path

    root = Path(evidence_root)
    folder = root / "whatsapp_databases"
    if not folder.exists():
        return False
    for pattern in ("msgstore.db.crypt12", "msgstore.db.crypt14", "msgstore.db.crypt15"):
        for candidate in folder.rglob(pattern):
            if candidate.is_file() and is_msgstore_backup_path(candidate):
                return True
    return False
