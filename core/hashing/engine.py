"""Forensic hashing engine.

Moved here (and hardened) from ``core/hashing_manager.py`` as part of the
Phase 1 architecture cleanup. ``core/hashing_manager.py`` now re-exports
``HashEngine`` as ``HashingManager`` for backward compatibility.

The previous implementation computed SHA-256 and MD5 by calling
``Path.read_bytes()`` twice, loading the entire file into memory on each
pass. That does not scale to large forensic artifacts (multi-gigabyte
video/backup files) and risks ``MemoryError`` on constrained examiner
workstations. :meth:`HashEngine.hash_file` now streams the file once in
fixed-size chunks and updates both digests incrementally.
"""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from core.utils.exceptions import HashingError

PathLike = Union[str, Path]

CHUNK_SIZE = 4 * 1024 * 1024  # 4 MiB


def sha256_of_file(path: PathLike, chunk_size: int = CHUNK_SIZE) -> str:
    """Stream-hash a single file with SHA-256 only."""
    sha256, _md5, _size = hash_file_dual(path, chunk_size=chunk_size)
    return sha256


def hash_file_dual(path: PathLike, chunk_size: int = CHUNK_SIZE) -> Tuple[str, str, int]:
    """Stream-hash a file once, returning ``(sha256_hex, md5_hex, size_bytes)``.

    The single shared chunked reader used by both :class:`HashEngine` and
    the acquisition collectors (:mod:`core.acquisition.base`), so a file
    pulled during acquisition is hashed exactly once -- not once per
    digest and not again during manifest generation.
    """
    sha256 = hashlib.sha256()
    md5 = hashlib.md5()
    size = 0
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            sha256.update(chunk)
            md5.update(chunk)
            size += len(chunk)
    return sha256.hexdigest(), md5.hexdigest(), size


class HashEngine:
    """Computes and persists cryptographic hashes for forensic evidence."""

    def __init__(self, root_dir: Optional[PathLike] = None) -> None:
        self.root_dir = Path(root_dir) if root_dir else Path(".")
        self.hashes_dir = self.root_dir / "hashes"
        self.hashes_dir.mkdir(parents=True, exist_ok=True)

    def hash_file(
        self,
        file_path: PathLike,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
    ) -> Dict[str, str]:
        """Compute SHA-256 and MD5 for ``file_path`` in a single streamed pass.

        ``case_number``/``device_uid`` are accepted for backward
        compatibility but no longer trigger an implicit database write --
        as of Phase 2, evidence registration (with full chain-of-custody
        metadata) is an explicit orchestration step owned by
        :class:`core.acquisition.engine.AcquisitionEngine`, not a side
        effect of hashing a file.
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")

        try:
            sha256_hex, md5_hex, size = hash_file_dual(path)
        except OSError as exc:
            raise HashingError(f"Failed to hash file {path}: {exc}") from exc

        return {
            "path": str(path),
            "sha256": sha256_hex,
            "md5": md5_hex,
            "size": str(size),
        }

    def hash_directory(
        self,
        directory: PathLike,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
    ) -> List[Dict[str, str]]:
        """Hash every file under ``directory`` and return the entry list."""
        directory_path = Path(directory)
        if not directory_path.exists():
            raise FileNotFoundError(f"Directory not found: {directory_path}")

        results = []
        for file_path in sorted(directory_path.rglob("*")):
            if file_path.is_file():
                results.append(self.hash_file(file_path, case_number=case_number, device_uid=device_uid))
        return results

    def write_manifest(
        self,
        manifest_path: Optional[Union[PathLike, List[Dict[str, str]]]] = None,
        entries: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        """Write a JSON + CSV hash manifest.

        Accepts either ``write_manifest(entries)`` or
        ``write_manifest(manifest_path=..., entries=...)`` for backward
        compatibility with existing callers.
        """
        if isinstance(manifest_path, list):
            entries = manifest_path
            manifest_path = None

        target_path = Path(manifest_path) if manifest_path else self.hashes_dir / "manifest.json"
        target_path.parent.mkdir(parents=True, exist_ok=True)
        data = entries or []
        with target_path.open("w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)

        csv_path = target_path.with_suffix(".csv")
        with csv_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["path", "sha256", "md5", "size"])
            writer.writeheader()
            writer.writerows(data)

        return {
            "manifest_json": str(target_path),
            "manifest_csv": str(csv_path),
            "entries": len(data),
        }

    def verify_file(
        self,
        file_path: PathLike,
        expected_sha256: Optional[str] = None,
        expected_md5: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Re-hash ``file_path`` and compare against expected digests."""
        hashes = self.hash_file(file_path)
        return {
            "path": hashes["path"],
            "sha256_match": expected_sha256 is None or hashes["sha256"] == expected_sha256,
            "md5_match": expected_md5 is None or hashes["md5"] == expected_md5,
            "sha256": hashes["sha256"],
            "md5": hashes["md5"],
        }


def hash_file(
    file_path: PathLike,
    root_dir: Optional[PathLike] = None,
    case_number: Optional[str] = None,
    device_uid: Optional[str] = None,
) -> Dict[str, str]:
    return HashEngine(root_dir=root_dir).hash_file(file_path, case_number=case_number, device_uid=device_uid)


def hash_directory(
    directory: PathLike,
    root_dir: Optional[PathLike] = None,
    case_number: Optional[str] = None,
    device_uid: Optional[str] = None,
) -> List[Dict[str, str]]:
    return HashEngine(root_dir=root_dir).hash_directory(directory, case_number=case_number, device_uid=device_uid)


def write_manifest(entries: List[Dict[str, str]], root_dir: Optional[PathLike] = None) -> Dict[str, Any]:
    return HashEngine(root_dir=root_dir).write_manifest(entries=entries)


def verify_file(file_path: PathLike, expected_sha256: Optional[str] = None, expected_md5: Optional[str] = None) -> Dict[str, Any]:
    return HashEngine().verify_file(file_path, expected_sha256, expected_md5)
