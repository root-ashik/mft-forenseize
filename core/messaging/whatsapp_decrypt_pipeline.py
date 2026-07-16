"""Decrypt acquired WhatsApp backups and prepare parser-ready msgstore.db files."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Dict, List, Optional

from core.messaging.whatsapp_backup_decrypt import (
    decrypt_whatsapp_backup,
    decrypted_output_path,
    is_msgstore_backup_path,
    missing_decrypt_dependencies,
)
from core.messaging.wa_contact_loader import discover_wa_db_backups
from core.messaging.whatsapp_key_resolver import find_key_files, resolve_backup_key
from core.utils.logger import get_logger

logger = get_logger(__name__)

ProgressCallback = Callable[[int, str, str], None]


def discover_crypt_backups(evidence_root: Path | str) -> List[Path]:
    """Find acquired msgstore chat-database backups only (not encrypted media)."""
    root = Path(evidence_root)
    patterns = ("msgstore.db.crypt12", "msgstore.db.crypt14", "msgstore.db.crypt15")
    found: List[Path] = []
    seen: set[str] = set()
    folder = root / "whatsapp_databases"
    if not folder.exists():
        return found
    preferred = folder / "com.whatsapp" / "backup_directory" / "msgstore.db.crypt15"
    if preferred.is_file() and is_msgstore_backup_path(preferred):
        return [preferred]
    for pattern in ("msgstore.db.crypt14", "msgstore.db.crypt12"):
        candidate = folder / "com.whatsapp" / "backup_directory" / pattern
        if candidate.is_file() and is_msgstore_backup_path(candidate):
            return [candidate]
    for pattern in patterns:
        for candidate in folder.rglob(pattern):
            if not candidate.is_file() or not is_msgstore_backup_path(candidate):
                continue
            resolved = str(candidate.resolve())
            if resolved in seen:
                continue
            seen.add(resolved)
            found.append(candidate)
    return sorted(found)


def decrypt_wa_db_backups(
    evidence_root: Path | str,
    *,
    hex_key: Optional[str] = None,
    force: bool = False,
    progress_callback: Optional[ProgressCallback] = None,
    progress_start: int = 45,
    progress_end: int = 60,
) -> Dict[str, object]:
    """Decrypt acquired ``wa.db.crypt*`` contact databases when a key is available."""
    root = Path(evidence_root)
    key = resolve_backup_key(root, hex_key=hex_key)
    backups = discover_wa_db_backups(root)
    result: Dict[str, object] = {
        "backups_found": len(backups),
        "key_available": key is not None,
        "decrypted": [],
        "skipped": [],
        "errors": [],
    }
    if not backups:
        return result
    dependency_error = missing_decrypt_dependencies()
    if dependency_error:
        result["errors"].append(dependency_error)
        return result
    if key is None:
        result["errors"].append("No decryption key available for wa.db contact database.")
        return result
    for index, encrypted in enumerate(backups):
        if progress_callback is not None:
            span = max(progress_end - progress_start, 1)
            percent = progress_start + int(span * index / max(len(backups), 1))
            progress_callback(percent, "Decrypting WhatsApp backups", f"Decrypting {encrypted.name}")
        output = decrypted_output_path(encrypted, root)
        if output.exists() and not force and output.stat().st_size > 0:
            result["skipped"].append({"encrypted": str(encrypted), "output": str(output), "reason": "already_decrypted"})
            continue
        decrypt_result = decrypt_whatsapp_backup(encrypted, key, output)
        entry = {"encrypted": str(encrypted), "output": str(output), "success": decrypt_result.success}
        if decrypt_result.success:
            result["decrypted"].append(entry)
        else:
            entry["error"] = decrypt_result.error
            result["errors"].append(f"{encrypted.name}: {decrypt_result.error}")
    return result


def decrypt_acquired_backups(
    evidence_root: Path | str,
    *,
    hex_key: Optional[str] = None,
    force: bool = False,
    progress_callback: Optional[ProgressCallback] = None,
) -> Dict[str, object]:
    """Decrypt all acquired crypt backups when a key is available."""
    root = Path(evidence_root)
    key = resolve_backup_key(root, hex_key=hex_key)
    backups = discover_crypt_backups(root)

    result: Dict[str, object] = {
        "backups_found": len(backups),
        "key_available": key is not None,
        "key_files": [str(path) for path in find_key_files(root)],
        "decrypted": [],
        "skipped": [],
        "errors": [],
    }

    if not backups:
        return result

    dependency_error = missing_decrypt_dependencies()
    if dependency_error:
        result["errors"].append(dependency_error)
        return result

    if key is None:
        result["errors"].append(
            "No decryption key — save the 64-character WhatsApp E2E backup key "
            "or acquire the key file from the device."
        )
        return result

    for index, encrypted in enumerate(backups):
        if progress_callback is not None:
            percent = 8 + int(36 * index / max(len(backups), 1))
            progress_callback(percent, "Decrypting WhatsApp backups", f"Decrypting {encrypted.name}")
        output = decrypted_output_path(encrypted, root)
        if output.exists() and not force and output.stat().st_size > 0:
            result["skipped"].append({"encrypted": str(encrypted), "output": str(output), "reason": "already_decrypted"})
            continue

        decrypt_result = decrypt_whatsapp_backup(encrypted, key, output)
        entry = {
            "encrypted": str(encrypted),
            "output": str(output),
            "success": decrypt_result.success,
        }
        if decrypt_result.success:
            result["decrypted"].append(entry)
        else:
            entry["error"] = decrypt_result.error
            result["errors"].append(f"{encrypted.name}: {decrypt_result.error}")
            logger.warning("Failed to decrypt %s: %s", encrypted, decrypt_result.error)

    wa_result = decrypt_wa_db_backups(
        root,
        hex_key=hex_key,
        force=force,
        progress_callback=progress_callback,
        progress_start=45,
        progress_end=60,
    )
    result["wa_db"] = wa_result
    if wa_result.get("errors"):
        result["errors"].extend(wa_result["errors"])

    return result
