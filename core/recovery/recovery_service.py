"""Query helpers for deleted/recovered evidence."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from core.recovery.recovery_engine import classify_recovery_kind, source_label
from database.repositories.evidence_repository import EvidenceRepository


FILE_TYPE_FILTERS = {
    "all": "All File Types",
    "image": "Images",
    "video": "Video",
    "audio": "Audio",
    "document": "Documents",
    "database": "Databases",
    "application": "Applications",
    "other": "Other",
}


def _record_kind(record: Dict[str, Any]) -> str:
    path = record.get("path") or record.get("destination_path") or ""
    artifact_type = (record.get("artifact_type") or "").lower()
    if artifact_type in FILE_TYPE_FILTERS:
        return artifact_type
    return classify_recovery_kind(Path(path))


def _recovery_source(record: Dict[str, Any]) -> str:
    source_path = (record.get("source_path") or "").lower()
    if "lost.dir" in source_path:
        return "lost_dir"
    if "whatsapp" in source_path and ".trash" in source_path:
        return "whatsapp_trash"
    if "telegram" in source_path:
        return "telegram_trash"
    if "google.android.apps.photos" in source_path:
        return "google_photos_trash"
    if ".trash" in source_path or "/trash" in source_path:
        return "trash"
    if "thumbnail" in source_path:
        return "thumbnails"
    if "/cache/" in source_path:
        return "orphan_scan"
    if record.get("collector_name") == "deleted_file_recovery":
        return "orphan_scan"
    return "other"


class DeletedRecoveryService:
    """Load recovered evidence rows and manifest summaries for the viewer."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.repo = EvidenceRepository(db_path)

    def load_recovered_records(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        rows = self.repo.filter(
            case_number=case_number,
            device_uid=device_uid,
            deleted_or_recovered=True,
        )
        if rows:
            return rows
        return self.repo.filter(
            case_number=case_number,
            device_uid=device_uid,
            collector_name="deleted_file_recovery",
        )

    def load_manifest(self, evidence_root: Path) -> Optional[RecoveryManifest]:
        return load_recovery_manifest(evidence_root / "recovered_deleted" / "recovery_manifest.json")

    def summarize(
        self,
        records: List[Dict[str, Any]],
        manifest: Optional[RecoveryManifest] = None,
    ) -> Dict[str, Any]:
        by_kind: Dict[str, int] = {}
        by_source: Dict[str, int] = {}
        total_bytes = 0
        for record in records:
            kind = _record_kind(record)
            source = _recovery_source(record)
            by_kind[kind] = by_kind.get(kind, 0) + 1
            by_source[source] = by_source.get(source, 0) + 1
            total_bytes += int(record.get("size") or 0)
        return {
            "total_files": len(records),
            "total_bytes": total_bytes,
            "by_kind": by_kind,
            "by_source": by_source,
            "manifest_files": manifest.total_files if manifest else 0,
            "locations_scanned": len(manifest.locations_scanned) if manifest else 0,
        }

    def filter_records(
        self,
        records: List[Dict[str, Any]],
        *,
        file_type: str = "all",
        source_key: str = "all",
        query: str = "",
    ) -> List[Dict[str, Any]]:
        query_lower = query.strip().lower()
        filtered: List[Dict[str, Any]] = []
        for record in records:
            kind = _record_kind(record)
            source = _recovery_source(record)
            if file_type != "all" and kind != file_type:
                continue
            if source_key != "all" and source != source_key:
                continue
            haystack = " ".join(
                [
                    str(record.get("filename", "")),
                    str(record.get("path", "")),
                    str(record.get("source_path", "")),
                    source_label(source),
                    kind,
                ]
            ).lower()
            if query_lower and query_lower not in haystack:
                continue
            record = dict(record)
            record["_recovery_kind"] = kind
            record["_recovery_source"] = source
            record["_recovery_source_label"] = source_label(source)
            filtered.append(record)
        return filtered
