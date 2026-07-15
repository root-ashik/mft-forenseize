"""Decrypt and load WhatsApp saved contact names from ``wa.db``."""

from __future__ import annotations

import sqlite3
import subprocess
from pathlib import Path
from typing import Dict, Optional

from core.messaging.whatsapp_backup_decrypt import decrypt_whatsapp_backup, decrypted_output_path
from core.messaging.whatsapp_key_resolver import resolve_backup_key


def discover_wa_db_backups(evidence_root: Path | str) -> list[Path]:
    """Find acquired encrypted WhatsApp contact databases."""
    root = Path(evidence_root)
    found: list[Path] = []
    seen: set[str] = set()
    preferred = [
        root / "whatsapp_documents" / "com.whatsapp" / "backup_directory" / "wa.db.crypt15",
        root / "whatsapp_databases" / "com.whatsapp" / "backup_directory" / "wa.db.crypt15",
        root / "whatsapp_media" / "com.whatsapp" / "media_directory" / "wa.db.crypt15",
    ]
    for candidate in preferred:
        if candidate.is_file():
            resolved = str(candidate.resolve())
            if resolved not in seen:
                seen.add(resolved)
                found.append(candidate)
    for pattern in ("wa.db.crypt15", "wa.db.crypt14", "wa.db.crypt12"):
        for candidate in root.rglob(pattern):
            if not candidate.is_file():
                continue
            resolved = str(candidate.resolve())
            if resolved in seen:
                continue
            seen.add(resolved)
            found.append(candidate)
    return sorted(found, key=lambda path: path.stat().st_size, reverse=True)


def ensure_wa_db_decrypted(evidence_root: Path | str, *, force: bool = False) -> Optional[Path]:
    """Decrypt the best available ``wa.db.crypt*`` backup when a key exists."""
    root = Path(evidence_root)
    plain_candidates = sorted(root.rglob("wa.db"))
    for candidate in plain_candidates:
        if candidate.is_file() and "decrypted" in candidate.parts:
            return candidate
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate

    key = resolve_backup_key(root)
    if key is None:
        return None

    for encrypted in discover_wa_db_backups(root):
        output = decrypted_output_path(encrypted, root)
        if output.exists() and not force and output.stat().st_size > 0:
            return output
        result = decrypt_whatsapp_backup(encrypted, key, output)
        if result.success and output.exists():
            return output
    return None


def _index_jid_value(names: Dict[str, str], jid: Optional[str], label: str) -> None:
    if not jid or not label:
        return
    text = str(jid).strip()
    if not text:
        return
    user = text.split("@", 1)[0]
    names[user] = label
    names[text] = label
    digits = "".join(ch for ch in user if ch.isdigit())
    if digits:
        names[digits] = label
        if len(digits) > 10:
            names[digits[-10:]] = label


def _try_pull_live_wa_db(evidence_root: Path) -> Optional[Path]:
    """Pull a live ``wa.db`` copy from the device when ADB is connected."""
    try:
        from core.adb_manager import is_device_connected, run_adb
    except Exception:
        return None
    if not is_device_connected():
        return None
    destination = evidence_root / "whatsapp_databases" / "live" / "wa.db"
    destination.parent.mkdir(parents=True, exist_ok=True)
    remote_paths = (
        "/sdcard/Android/media/com.whatsapp/WhatsApp/Databases/wa.db",
        "/storage/emulated/0/Android/media/com.whatsapp/WhatsApp/Databases/wa.db",
        "/sdcard/WhatsApp/Databases/wa.db",
        "/storage/emulated/0/WhatsApp/Databases/wa.db",
    )
    for remote in remote_paths:
        try:
            if destination.exists():
                destination.unlink()
            run_adb(["pull", remote, str(destination)])
            if destination.exists() and destination.stat().st_size > 0:
                return destination
        except Exception:
            continue

    internal_destination = evidence_root / "whatsapp_databases" / "live" / "wa_internal.db"
    internal_destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        from core.adb_manager import ADBManager

        manager = ADBManager()
        adb_path = manager.adb_path
        if not adb_path:
            return None
        if internal_destination.exists():
            internal_destination.unlink()
        result = subprocess.run(
            [adb_path, "exec-out", "run-as", "com.whatsapp", "cat", "databases/wa.db"],
            capture_output=True,
            timeout=120,
            check=False,
        )
        if result.returncode == 0 and result.stdout and len(result.stdout) > 1024:
            internal_destination.write_bytes(result.stdout)
            return internal_destination
    except Exception:
        pass
    return None


def _load_names_from_db(db_path: Path) -> Dict[str, str]:
    names: Dict[str, str] = {}
    conn = None
    try:
        conn = sqlite3.connect(db_path, uri=False)
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        table_specs = {
            "wa_contacts": ("jid", ("display_name", "wa_name", "nickname", "given_name", "family_name")),
            "wa_address_book": ("jid", ("display_name", "given_name", "family_name", "nickname")),
            "wa_vnames": ("jid", ("verified_name",)),
            "wa_vnames_localized": ("jid", ("verified_name",)),
            "wa_names": ("jid", ("name", "display_name")),
        }
        for table, (jid_col, name_cols) in table_specs.items():
            if table not in tables:
                continue
            cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
            if jid_col not in cols:
                continue
            available_name_cols = [col for col in name_cols if col in cols]
            if not available_name_cols:
                continue
            number_col = "number" if "number" in cols else None
            select_cols = [jid_col, *available_name_cols]
            if number_col:
                select_cols.append(number_col)
            query = f"SELECT {', '.join(select_cols)} FROM {table}"
            for row in conn.execute(query):
                row_map = dict(zip(select_cols, row))
                label = next(
                    (str(row_map[col]).strip() for col in available_name_cols if row_map.get(col)),
                    "",
                )
                if not label or _is_numeric_label(label):
                    continue
                _index_jid_value(names, row_map.get(jid_col), label)
                if number_col and row_map.get(number_col):
                    digits = "".join(ch for ch in str(row_map[number_col]) if ch.isdigit())
                    if digits:
                        names[digits] = label
                        if len(digits) > 10:
                            names[digits[-10:]] = label
        if "wa_contact_details" in tables:
            detail_cols = {row[1] for row in conn.execute("PRAGMA table_info(wa_contact_details)")}
            if {"lid", "type", "value"}.issubset(detail_cols):
                for row in conn.execute(
                    """
                    SELECT lid, value
                    FROM wa_contact_details
                    WHERE value IS NOT NULL
                      AND TRIM(value) != ''
                      AND LOWER(type) IN ('display_name', 'name', 'nickname', 'verified_name', 'push_name')
                    """
                ):
                    label = str(row[1]).strip()
                    if label and not _is_numeric_label(label):
                        _index_jid_value(names, row[0], label)
    except sqlite3.Error:
        return names
    finally:
        if conn is not None:
            conn.close()
    return names


def _is_numeric_label(value: str) -> bool:
    stripped = (
        value.replace("@", "")
        .replace(".", "")
        .replace("_", "")
        .replace("-", "")
        .replace(" ", "")
        .replace("+", "")
    )
    return stripped.isdigit()


def load_wa_contact_names(evidence_root: Path | str) -> Dict[str, str]:
    """Load WhatsApp saved names from decrypted or live ``wa.db`` files."""
    root = Path(evidence_root)
    names: Dict[str, str] = {}
    db_paths: list[Path] = []

    live_db = _try_pull_live_wa_db(root)
    if live_db is not None:
        db_paths.append(live_db)

    decrypted = ensure_wa_db_decrypted(root)
    if decrypted is not None:
        db_paths.append(decrypted)

    for candidate in root.rglob("wa.db"):
        if candidate.is_file() and candidate.stat().st_size > 0:
            db_paths.append(candidate)

    seen: set[str] = set()
    for db_path in db_paths:
        resolved = str(db_path.resolve())
        if resolved in seen:
            continue
        seen.add(resolved)
        names.update(_load_names_from_db(db_path))
    return names
