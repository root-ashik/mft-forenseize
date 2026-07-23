"""Forensic mail export — EML, MBOX, CSV, and attachment bundles."""

from __future__ import annotations

import csv
import json
import zipfile
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from core.mail.engine import MailInvestigationEngine
from core.mail.mbox_extractor import read_mbox_message_bytes
from core.mail.mail_store import MailStore


def _message_bytes(engine: MailInvestigationEngine, payload: Dict[str, object]) -> bytes:
    metadata = payload.get("metadata_json") or {}
    if isinstance(metadata, str):
        try:
            metadata = json.loads(metadata)
        except json.JSONDecodeError:
            metadata = {}
    mbox_path = metadata.get("mbox_path") or payload.get("source_path")
    mbox_index = metadata.get("mbox_index")
    if mbox_path is not None and mbox_index is not None:
        data = read_mbox_message_bytes(Path(str(mbox_path)), int(mbox_index))
        if data:
            return data
    source_path = Path(str(payload.get("source_path") or ""))
    if source_path.is_file():
        return source_path.read_bytes()
    headers = str(payload.get("headers_raw") or "")
    body = str(payload.get("body_plain") or payload.get("body_html") or "")
    return f"{headers}\n\n{body}".encode("utf-8", errors="replace")


def export_message_eml(engine: MailInvestigationEngine, message_id: int, destination: Path) -> Path:
    payload = engine.get_message(message_id)
    if not payload:
        raise FileNotFoundError(f"Message {message_id} not found")
    destination.parent.mkdir(parents=True, exist_ok=True)
    data = _message_bytes(engine, payload)
    destination.write_bytes(data)
    return destination


def export_messages_csv(rows: Iterable[Dict[str, object]], destination: Path) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = (
        "message_id",
        "folder",
        "subject",
        "sender",
        "recipients_to",
        "date_utc",
        "message_id_header",
        "sha256",
        "md5",
        "has_attachments",
        "size_bytes",
        "import_key",
    )
    with destination.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fieldnames})
    return destination


def export_import_source(
    engine: MailInvestigationEngine,
    import_key: str,
    destination: Path,
    *,
    format: str = "mbox",
) -> Path:
    """Export one imported source to MBOX, CSV, or ZIP-of-EML."""
    rows, _ = engine.store.search_messages(import_key=import_key, limit=1_000_000, offset=0)
    if not rows:
        raise FileNotFoundError(f"No messages found for import source '{import_key}'")

    destination.parent.mkdir(parents=True, exist_ok=True)
    fmt = format.lower()
    if fmt == "csv":
        return export_messages_csv(rows, destination)

    if fmt == "eml_zip":
        with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for row in rows:
                message_id = int(row["message_id"])
                payload = engine.get_message(message_id)
                if not payload:
                    continue
                data = _message_bytes(engine, payload)
                name = f"{message_id}_{sanitize_stub(payload.get('subject') or 'message')}.eml"
                archive.writestr(name, data)
        return destination

    if fmt == "mbox":
        with destination.open("wb") as handle:
            for row in rows:
                message_id = int(row["message_id"])
                payload = engine.get_message(message_id)
                if not payload:
                    continue
                data = _message_bytes(engine, payload)
                handle.write(b"From - " + b" " * 20 + b"\n")
                handle.write(data.replace(b"\n", b"\n").replace(b"\r\n", b"\n"))
                if not data.endswith(b"\n"):
                    handle.write(b"\n")
                handle.write(b"\n")
        return destination

    raise ValueError(f"Unsupported export format: {format}")


def sanitize_stub(value: object, limit: int = 48) -> str:
    text = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in str(value or "message"))
    return text[:limit] or "message"
