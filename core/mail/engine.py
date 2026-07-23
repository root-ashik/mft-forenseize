"""Forensic mail investigation engine."""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

from core.evidence_manager import EvidenceManager
from core.mail.detector import detect_mail_format
from core.mail.import_loader import iter_messages_from_source
from core.mail.mail_store import MailStore
from core.mail.models import MailImportResult, MailMessageRecord
from core.mail.path_utils import sanitize_filename
from core.mail.source_profiles import detect_source_profile
from core.mail.folder_inference import resolve_folder
from core.mail.mbox_extractor import iter_mbox_message_bytes
from core.mail.parsers.mbox_parser import estimate_mbox_message_count
from core.mail.parsers.rfc822_parser import _split_headers_raw, _strip_mbox_envelope
from core.mail.threading import get_conversation_messages, list_conversations
from core.mail.timeline_bridge import publish_mail_timeline

_BATCH_COMMIT_SIZE = 250
_TIMELINE_CHUNK_SIZE = 500
_SKIP_COPY_SUFFIXES = {".zip", ".mbox"}
_MBOX_FORMATS = {"mbox"}


class MailImportCancelled(Exception):
    """Raised when the user cancels a long-running mail import."""


class MailInvestigationEngine:
    """Import, index, and query mail evidence for one case."""

    def __init__(
        self,
        case_number: str,
        *,
        device_uid: str = "mail_import",
        cases_root: Optional[Path] = None,
        evidence_manager: Optional[EvidenceManager] = None,
    ) -> None:
        self.case_number = case_number
        self.device_uid = device_uid
        self.store = MailStore(case_number, cases_root=cases_root)
        self.mail_root = self.store.mail_root
        self.import_root = self.mail_root / "imported"
        self.import_root.mkdir(parents=True, exist_ok=True)
        self.evidence_manager = evidence_manager or EvidenceManager()

    def import_path(
        self,
        source: Path,
        *,
        progress: Optional[Callable[[int, str], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> MailImportResult:
        source = Path(source)
        fmt = detect_mail_format(source)
        profile = detect_source_profile(source)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        staging = self.import_root / f"{stamp}_{sanitize_filename(source.stem)}"
        staging.mkdir(parents=True, exist_ok=True)
        fast_mbox = fmt in _MBOX_FORMATS and source.is_file()
        estimated_total = estimate_mbox_message_count(source) if fast_mbox else 0

        if source.is_file() and source.suffix.lower() not in _SKIP_COPY_SUFFIXES:
            dest = staging / source.name
            if source.resolve() != dest.resolve():
                if progress:
                    progress(1, f"Copying {source.name}…")
                shutil.copy2(source, dest)

        warnings: List[str] = []
        if profile and profile.key in {"outlook_pst", "outlook_ost"}:
            warnings.append(f"{profile.label} detected — export to EML/MBOX/MSG and import those files.")
        elif profile:
            warnings.append(f"Detected source profile: {profile.label}")
        if fast_mbox:
            warnings.append("Fast MBOX import enabled — attachments extract on first open.")

        mailbox_name = source.name
        import_key = f"{stamp}_{sanitize_filename(source.stem)}"
        folder_ids: Dict[str, int] = {}
        indexed = 0
        skipped_duplicates = 0
        attachments_count = 0
        evidence_count = 0
        timeline_count = 0
        cancelled = False
        resolved_format = fmt
        timeline_chunk: List[MailMessageRecord] = []
        small_import_records: List[MailMessageRecord] = []

        if fast_mbox and source.is_file():
            if progress:
                progress(1, f"Registering MBOX archive ({source.name})…")
            evidence_count += self._register_mbox_archive(source, progress=progress, should_cancel=should_cancel)
            if should_cancel and should_cancel():
                raise MailImportCancelled("Mail import cancelled.")

        conn = self.store._connect()
        try:
            self.store.apply_bulk_pragmas(conn)
            for record in iter_messages_from_source(
                source,
                staging,
                progress=progress,
                should_cancel=should_cancel,
            ):
                if should_cancel and should_cancel():
                    cancelled = True
                    break

                folder = record.folder or "Inbox"
                if folder not in folder_ids:
                    folder_ids[folder] = self.store.upsert_mailbox(
                        import_key,
                        folder,
                        str(source),
                        import_key=import_key,
                        display_name=mailbox_name,
                        conn=conn,
                    )
                record.metadata["import_key"] = import_key
                record.metadata["display_name"] = mailbox_name
                record.mailbox = import_key
                record.message_key = f"{import_key}:{record.message_key}"

                if not fast_mbox:
                    evidence_count += self._register_message_evidence(record)
                    for attachment in record.attachments:
                        if attachment.local_path:
                            evidence_count += self._register_attachment_evidence(record, attachment)
                            attachments_count += 1
                elif record.attachments:
                    attachments_count += len(record.attachments)

                _, inserted = self.store.insert_message(
                    record, mailbox_id=folder_ids[folder], import_key=import_key, conn=conn
                )
                if not inserted:
                    skipped_duplicates += 1
                    continue
                indexed += 1

                if fast_mbox:
                    timeline_chunk.append(record)
                else:
                    small_import_records.append(record)

                if progress and (indexed == 1 or indexed % 10 == 0):
                    progress(
                        min(
                            94,
                            80 + int(14 * indexed / max(estimated_total or indexed + 50, 1)),
                        ),
                        f"Indexed {indexed:,} message(s)…",
                    )

                if indexed % _BATCH_COMMIT_SIZE == 0:
                    conn.commit()

            conn.commit()
        finally:
            conn.close()

        if cancelled:
            raise MailImportCancelled(
                f"Import cancelled after indexing {indexed:,} message(s)."
                if indexed
                else "Mail import cancelled."
            )

        if skipped_duplicates and not indexed:
            warnings.append(
                f"This MBOX was already imported ({skipped_duplicates:,} duplicate message(s) skipped)."
            )

        if indexed == 0:
            return MailImportResult(
                format=resolved_format or fmt,
                messages_indexed=0,
                attachments_indexed=0,
                evidence_registered=0,
                warnings=warnings or ["Unrecognized mail format"],
                source_profile=profile.label if profile else None,
            )

        if timeline_chunk:
            if progress:
                progress(96, f"Publishing timeline for {len(timeline_chunk):,} message(s)…")
            for offset in range(0, len(timeline_chunk), _TIMELINE_CHUNK_SIZE):
                if should_cancel and should_cancel():
                    raise MailImportCancelled("Mail import cancelled.")
                chunk = timeline_chunk[offset : offset + _TIMELINE_CHUNK_SIZE]
                timeline_count += publish_mail_timeline(
                    chunk,
                    case_number=self.case_number,
                    device_uid=self.device_uid,
                    include_attachments=False,
                )
            timeline_chunk.clear()
        elif not fast_mbox and small_import_records:
            if progress:
                progress(96, "Publishing timeline events…")
            timeline_count = publish_mail_timeline(
                small_import_records,
                case_number=self.case_number,
                device_uid=self.device_uid,
            )

        if progress:
            progress(100, "Mail import complete")
        return MailImportResult(
            format=resolved_format or fmt,
            messages_indexed=indexed,
            attachments_indexed=attachments_count,
            evidence_registered=evidence_count,
            warnings=warnings,
            source_profile=profile.label if profile else None,
            timeline_events=timeline_count,
            import_key=import_key if indexed else None,
        )

    def _register_mbox_archive(
        self,
        source: Path,
        *,
        progress: Optional[Callable[[int, str], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> int:
        if not source.is_file():
            return 0
        stat = source.stat()
        size = stat.st_size
        sha256: Optional[str] = None
        md5: Optional[str] = None
        integrity_status: Optional[str] = None
        if size > 32 * 1024 * 1024:
            sha256 = ""
            md5 = ""
            integrity_status = "hash_deferred"
            if progress:
                progress(
                    2,
                    f"Registered {source.name} ({size / (1024 * 1024):.0f} MB) — indexing messages…",
                )
        else:
            if progress:
                progress(2, f"Hashing MBOX archive ({source.name})…")
            if should_cancel and should_cancel():
                return 0
        row = self.evidence_manager.register_file(
            self.case_number,
            self.device_uid,
            source,
            category="mail",
            collector_name="mail_import",
            artifact_type="email_archive",
            mime_type="application/mbox",
            size=size,
            sha256=sha256,
            md5=md5,
            integrity_status=integrity_status,
        )
        return 1

    def ensure_message_attachments(self, payload: Dict[str, object], staging_dir: Path) -> List[Dict[str, object]]:
        """Extract deferred MBOX attachments on first access."""
        import json

        from core.mail.mbox_extractor import extract_attachments_to_staging, read_mbox_message_bytes

        metadata = payload.get("metadata_json") or payload.get("metadata") or {}
        if isinstance(metadata, str):
            try:
                metadata = json.loads(metadata)
            except json.JSONDecodeError:
                metadata = {}
        if not metadata.get("attachments_deferred"):
            return list(payload.get("attachments") or [])

        mbox_path = metadata.get("mbox_path") or payload.get("source_path")
        mbox_index = metadata.get("mbox_index")
        message_key = payload.get("message_key") or f"mbox:{payload.get('message_id')}"
        if mbox_path is None or mbox_index is None:
            return list(payload.get("attachments") or [])

        data = read_mbox_message_bytes(Path(str(mbox_path)), int(mbox_index))
        if not data:
            return list(payload.get("attachments") or [])

        extracted = extract_attachments_to_staging(data, staging_dir, str(message_key))
        message_id = int(payload["message_id"])
        conn = self.store._connect()
        try:
            conn.execute("DELETE FROM mail_attachments WHERE message_id = ?", (message_id,))
            for attachment in extracted:
                self._register_attachment_evidence_record(attachment)
                conn.execute(
                    """
                    INSERT INTO mail_attachments (
                        message_id, filename, mime_type, size_bytes, sha256, md5,
                        local_path, evidence_id, content_id, is_inline
                    ) VALUES (?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        message_id,
                        attachment.filename,
                        attachment.mime_type,
                        attachment.size,
                        attachment.sha256,
                        attachment.md5,
                        attachment.local_path,
                        attachment.evidence_id,
                        attachment.content_id,
                        1 if attachment.is_inline else 0,
                    ),
                )
            metadata = dict(metadata)
            metadata["attachments_deferred"] = False
            conn.execute(
                "UPDATE messages SET metadata_json = ? WHERE message_id = ?",
                (json.dumps(metadata), message_id),
            )
            conn.commit()
        finally:
            conn.close()

        refreshed = self.store.get_message(message_id)
        return list((refreshed or {}).get("attachments") or [])

    def _register_message_evidence(self, record: MailMessageRecord) -> int:
        source = Path(record.source_path)
        if not source.is_file():
            return 0
        mime = "application/vnd.ms-outlook" if record.source_format == "msg" else "message/rfc822"
        row = self.evidence_manager.register_file(
            self.case_number,
            self.device_uid,
            source,
            category="mail",
            collector_name="mail_import",
            artifact_type="email_message",
            mime_type=mime,
            sha256=record.sha256,
            md5=record.md5,
            size=record.size_bytes,
        )
        record.evidence_id = row.get("id") or row.get("evidence_id")
        return 1

    def _register_attachment_evidence(self, record: MailMessageRecord, attachment) -> int:
        return self._register_attachment_evidence_record(attachment)

    def _register_attachment_evidence_record(self, attachment) -> int:
        path = Path(attachment.local_path)
        if not path.is_file():
            return 0
        row = self.evidence_manager.register_file(
            self.case_number,
            self.device_uid,
            path,
            category="mail",
            collector_name="mail_import",
            artifact_type="email_attachment",
            mime_type=attachment.mime_type,
            sha256=attachment.sha256,
            md5=attachment.md5,
            size=attachment.size,
        )
        attachment.evidence_id = row.get("id") or row.get("evidence_id")
        return 1

    def search(self, **kwargs) -> Dict[str, object]:
        rows, total = self.store.search_messages(**kwargs)
        return {"rows": rows, "total": total}

    def list_import_sources(self) -> List[Dict[str, object]]:
        return self.store.list_import_sources()

    def folder_counts(self, *, import_key: Optional[str] = None) -> Dict[str, int]:
        return self.store.count_by_folder(import_key=import_key)

    def message_count(self, *, import_key: Optional[str] = None) -> int:
        return self.store.count_messages(import_key=import_key)

    def list_conversations(self, **kwargs) -> Dict[str, object]:
        rows, total = list_conversations(self.store, **kwargs)
        return {"rows": rows, "total": total}

    def get_thread_messages(self, thread_key: str) -> List[Dict[str, object]]:
        return get_conversation_messages(self.store, thread_key)

    def get_message(self, message_id: int) -> Optional[Dict[str, object]]:
        return self.store.get_message(message_id)

    def list_mailboxes(self) -> List[Dict[str, object]]:
        return self.store.list_mailboxes()

    def export_source(
        self,
        import_key: str,
        destination: Path,
        *,
        format: str = "mbox",
    ) -> Path:
        from core.mail.export import export_import_source

        return export_import_source(self, import_key, destination, format=format)

    def export_message(self, message_id: int, destination: Path) -> Path:
        from core.mail.export import export_message_eml

        return export_message_eml(self, message_id, destination)

    def refolder_indexed_messages(
        self,
        *,
        mbox_path: Optional[Path] = None,
        progress: Optional[Callable[[int, str], None]] = None,
    ) -> Dict[str, int]:
        """Re-assign folders (and headers) from Gmail labels for an existing MBOX import."""
        path = Path(mbox_path) if mbox_path else self._find_latest_mbox()
        if path is None or not path.is_file():
            return {}

        rows = self.store.list_message_keys_and_folders()
        index_to_message_ids: Dict[int, List[int]] = {}
        for row in rows:
            message_key = str(row["message_key"])
            parts = message_key.split(":")
            if len(parts) < 4 or parts[0] != "mbox":
                continue
            try:
                mbox_index = int(parts[2])
            except ValueError:
                continue
            index_to_message_ids.setdefault(mbox_index, []).append(int(row["message_id"]))

        if not index_to_message_ids:
            return {}

        updated = 0
        folder_counts: Dict[str, int] = {}
        total = max(len(rows), 1)

        conn = self.store._connect()
        try:
            for mbox_index, data in iter_mbox_message_bytes(path):
                message_ids = index_to_message_ids.get(mbox_index)
                if not message_ids:
                    continue
                payload = _strip_mbox_envelope(data)
                headers_raw = _split_headers_raw(payload)
                folder = resolve_folder(path, headers_raw=headers_raw)
                for message_id in message_ids:
                    conn.execute(
                        "UPDATE messages SET folder = ?, headers_raw = ? WHERE message_id = ?",
                        (folder, headers_raw, message_id),
                    )
                    folder_counts[folder] = folder_counts.get(folder, 0) + 1
                    updated += 1
                if progress and (updated == 1 or updated % 250 == 0):
                    progress(min(99, int(100 * updated / total)), f"Re-filing message {updated:,}/{len(rows):,}…")
            conn.commit()
        finally:
            conn.close()
        return folder_counts

    def _find_latest_mbox(self) -> Optional[Path]:
        candidates = sorted(self.import_root.glob("**/*.mbox"), key=lambda item: item.stat().st_mtime, reverse=True)
        return candidates[0] if candidates else None

    def headers_need_repair(self) -> bool:
        return self.store.count_empty_headers() > max(10, self.message_count() // 2)
