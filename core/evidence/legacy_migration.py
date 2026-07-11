"""One-time backfill of pre-Phase-3.2 ``evidence_index.json`` data into SQLite.

Cases acquired before Phase 3.2 never registered a per-file ``evidence``
row -- their only metadata record is ``evidence_index.json`` on disk.
Phase 3.3's Evidence Viewer reads exclusively from the database, so this
module bridges those older cases forward exactly once: if a (case,
device) pair has zero evidence rows in the database but an
``evidence_index.json`` exists on disk, its entries are imported through
the same :meth:`core.evidence.manager.EvidenceManager.register_file`
workflow acquisition already uses, and the pair is marked migrated via
:class:`database.repositories.migration_repository.EvidenceMigrationRepository`
so the import can never run twice.

After a pair is marked migrated (whether or not anything was actually
imported), :func:`migrate_legacy_evidence_index` never touches the
filesystem for that pair again -- callers should treat this as the *only*
place the Evidence Viewer's data layer reads ``evidence_index.json``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from core.evidence.classifier import EvidenceClassifier
from core.evidence.manager import EvidenceManager
from core.hashing.engine import hash_file_dual
from database.repositories.evidence_repository import EvidenceRepository
from database.repositories.migration_repository import EvidenceMigrationRepository


def migrate_legacy_evidence_index(
    case_number: str,
    device_uid: str,
    device_root: Path,
    db_path: Optional[str] = None,
) -> int:
    """Import a legacy ``evidence_index.json`` into the database exactly once.

    Returns the number of records imported. Returns ``0`` (without
    touching the filesystem) once this pair has already been migrated, or
    if the database already holds evidence for it -- migration is only
    ever a bridge for data that predates per-file registration, never a
    re-sync mechanism.
    """
    migrations = EvidenceMigrationRepository(db_path)
    if migrations.is_migrated(case_number, device_uid):
        return 0

    evidence_repository = EvidenceRepository(db_path)
    if evidence_repository.count(case_number=case_number, device_uid=device_uid) > 0:
        # Already has first-class rows (acquired under Phase 3.2+, or a
        # previous migration that predates this bookkeeping table) --
        # nothing to backfill, just record that this pair is settled.
        migrations.mark_migrated(case_number, device_uid, source_path=None, records_imported=0)
        return 0

    index_path = Path(device_root) / "evidence_index.json"
    if not index_path.exists():
        migrations.mark_migrated(case_number, device_uid, source_path=None, records_imported=0)
        return 0

    try:
        payload = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        migrations.mark_migrated(case_number, device_uid, source_path=str(index_path), records_imported=0)
        return 0

    if not isinstance(payload, list):
        migrations.mark_migrated(case_number, device_uid, source_path=str(index_path), records_imported=0)
        return 0

    manager = EvidenceManager(db_path)
    imported = 0
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        relative_path = entry.get("path")
        if not relative_path:
            continue
        absolute_path = Path(device_root) / relative_path
        if not absolute_path.exists():
            continue

        sha256_hex = entry.get("sha256") or entry.get("hash")
        md5_hex = entry.get("md5")
        size = entry.get("size")
        if not sha256_hex or not md5_hex:
            # Pre-Phase-1 entries only recorded a single "hash" (sha256)
            # and never an md5 -- hash once, in chunks, rather than
            # letting register_file() fall back to reading the whole
            # file into memory to fill in the missing digest.
            sha256_hex, md5_hex, size = hash_file_dual(absolute_path)

        category = entry.get("category") or EvidenceClassifier.classify_display_category(
            str(absolute_path), absolute_path.suffix
        )

        try:
            manager.register_file(
                case_number,
                device_uid,
                absolute_path,
                sha256=sha256_hex,
                md5=md5_hex,
                size=size,
                category=category,
                source_path=entry.get("source_path") or entry.get("source"),
                collector_name=entry.get("collector"),
                acquisition_status="acquired",
            )
            imported += 1
        except Exception:
            continue

    migrations.mark_migrated(case_number, device_uid, source_path=str(index_path), records_imported=imported)
    return imported
