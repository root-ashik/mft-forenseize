"""Backward-compatible import path for :mod:`core.hashing.engine`.

Hashing logic now lives in ``core/hashing/engine.py`` as part of the
Phase 1 architecture cleanup. ``HashingManager`` is kept as an alias of
``HashEngine`` so existing imports and the test suite continue to work
unchanged.
"""

from core.hashing.engine import (
    HashEngine,
    hash_directory,
    hash_file,
    verify_file,
    write_manifest,
)

HashingManager = HashEngine

__all__ = [
    "HashEngine",
    "HashingManager",
    "hash_directory",
    "hash_file",
    "verify_file",
    "write_manifest",
]
