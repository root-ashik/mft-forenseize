"""Decrypt lawfully acquired WhatsApp .crypt12/.crypt14/.crypt15 backup files.

Uses the open-source ``wa-crypt-tools`` algorithms (AES-GCM + gzip SQLite).
A valid device backup key is required — either a 64-character hex E2E key or
the ``key`` / ``encrypted_backup.key`` file from the device.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Union

from core.utils.logger import get_logger

logger = get_logger(__name__)

KeyInput = Union[str, Path, bytes]
SQLITE_HEADER = b"SQLite format 3\x00"


@dataclass(frozen=True)
class WhatsAppDecryptResult:
    success: bool
    output_path: Optional[Path] = None
    error: Optional[str] = None
    crypt_version: Optional[str] = None


def is_crypt_backup_path(path: Path) -> bool:
    name = path.name.lower()
    return name.endswith((".crypt12", ".crypt14", ".crypt15")) or (
        "crypt" in name and "msgstore" in name
    )


def is_msgstore_backup_path(path: Path) -> bool:
    """True only for the main full chat backup (msgstore.db.crypt*), not increment shards."""
    if not is_crypt_backup_path(path):
        return False
    name = path.name.lower()
    if ".was.crypt" in name or ".webp.crypt" in name:
        return False
    # Dated shards (msgstore-2026-07-12.1.db.crypt14) and increment packs are not
    # standalone SQLite databases — decrypting them always fails validation.
    if name in ("msgstore.db.crypt12", "msgstore.db.crypt14", "msgstore.db.crypt15"):
        return True
    return False


def missing_decrypt_dependencies() -> Optional[str]:
    """Return a user-facing message when decrypt libraries are not installed."""
    try:
        from Cryptodome.Cipher import AES  # noqa: F401
        from wa_crypt_tools.lib.db.dbfactory import DatabaseFactory  # noqa: F401
        return None
    except ImportError as exc:
        return (
            "WhatsApp decryption libraries are not installed.\n\n"
            "Close MFT-Pro, then run in a terminal:\n"
            "  pip install pycryptodomex wa-crypt-tools protobuf javaobj-py3\n\n"
            f"Details: {exc}"
        )


def _load_crypt_key(key_input: KeyInput):
    from wa_crypt_tools.lib.key.keyfactory import KeyFactory

    if isinstance(key_input, bytes):
        if len(key_input) == 32:
            from wa_crypt_tools.lib.key.key15 import Key15

            return Key15(keyarray=key_input)
        if len(key_input) == 131:
            from wa_crypt_tools.lib.key.key14 import Key14

            return Key14(keyarray=key_input)
        raise ValueError(f"Unsupported raw key length: {len(key_input)}")

    text = str(key_input).strip()
    if len(text) == 64 and all(ch in "0123456789abcdefABCDEF" for ch in text):
        return KeyFactory.from_hex(text)

    path = Path(text)
    if path.exists():
        return KeyFactory.from_file(path)

    raise ValueError(
        "WhatsApp backup key not found. Provide a 64-character hex E2E key "
        "or a key file (key / encrypted_backup.key)."
    )


def decrypt_whatsapp_backup(
    encrypted_path: Path | str,
    key_input: KeyInput,
    output_path: Path | str,
) -> WhatsAppDecryptResult:
    """Decrypt one acquired WhatsApp backup into a plain ``msgstore.db`` SQLite file."""
    encrypted_path = Path(encrypted_path)
    output_path = Path(output_path)

    if not encrypted_path.exists():
        return WhatsAppDecryptResult(success=False, error=f"Encrypted backup not found: {encrypted_path}")

    dependency_error = missing_decrypt_dependencies()
    if dependency_error:
        return WhatsAppDecryptResult(success=False, error=dependency_error)

    try:
        from Cryptodome.Cipher import AES
        from wa_crypt_tools.lib.db.dbfactory import DatabaseFactory
        from wa_crypt_tools.lib.utils import test_decompression

        key = _load_crypt_key(key_input)
        crypt_version = type(key).__name__.replace("Key", "crypt").lower()

        with encrypted_path.open("rb") as encrypted:
            db = DatabaseFactory.from_file(encrypted)
            payload = encrypted.read()
            decrypted_compressed = db.decrypt(key, payload)

        try:
            sqlite_bytes = zlib.decompress(decrypted_compressed)
        except zlib.error:
            sqlite_bytes = decrypted_compressed

        if len(sqlite_bytes) >= 16 and sqlite_bytes[:16] == SQLITE_HEADER:
            valid = True
        else:
            sample = sqlite_bytes[: min(len(sqlite_bytes), 65536)]
            valid = test_decompression(sample)

        if not valid:
            return WhatsAppDecryptResult(
                success=False,
                error="Decryption failed — wrong key or corrupted backup file.",
                crypt_version=crypt_version,
            )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(sqlite_bytes)
        logger.info("Decrypted WhatsApp backup %s -> %s", encrypted_path.name, output_path)

        return WhatsAppDecryptResult(
            success=True,
            output_path=output_path,
            crypt_version=crypt_version,
        )
    except Exception as exc:
        logger.warning("WhatsApp backup decryption failed for %s: %s", encrypted_path, exc)
        return WhatsAppDecryptResult(success=False, error=str(exc))


def decrypted_output_path(encrypted_path: Path, evidence_root: Path) -> Path:
    """Stable decrypted output path beside the encrypted artifact."""
    stem = encrypted_path.name
    for suffix in (".crypt15", ".crypt14", ".crypt12"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    if not stem.endswith(".db"):
        stem = f"{stem}.db"
    try:
        relative = encrypted_path.relative_to(evidence_root)
        return evidence_root / "whatsapp_databases" / "decrypted" / relative.parent / stem
    except ValueError:
        return evidence_root / "whatsapp_databases" / "decrypted" / stem
