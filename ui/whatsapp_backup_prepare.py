"""Prompt for WhatsApp E2E backup key and run decryption before parsing."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

ProgressCallback = Callable[[int, str, str], None]

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
)

from core.messaging.bootstrap import create_messaging_engine
from core.messaging.parser_base import ParserContext
from core.messaging.whatsapp_decrypt_pipeline import decrypt_acquired_backups
from core.messaging.whatsapp_key_resolver import has_encrypted_backups, resolve_backup_key
from core.messaging.whatsapp_key_store import clear_hex_key, device_root_from_evidence, save_hex_key
from database.case_manager import case_manager


def build_success_message(result: Dict[str, object]) -> str:
    """User-facing summary when decrypt/parse completes successfully."""
    if result.get("skipped_parse"):
        return "WhatsApp chats are already loaded for this device."

    decrypted = [item for item in (result.get("decrypted") or []) if isinstance(item, dict)]
    skipped = [item for item in (result.get("skipped") or []) if isinstance(item, dict)]
    parse_result = result.get("parse_result") if isinstance(result.get("parse_result"), dict) else {}

    lines = []
    if decrypted:
        lines.append(f"Decrypted {len(decrypted)} WhatsApp backup file(s).")
    elif skipped:
        lines.append(f"Using {len(skipped)} previously decrypted WhatsApp backup file(s).")

    if result.get("parsed"):
        sources = int(parse_result.get("sources_processed") or 0)
        messages = int(parse_result.get("new_messages") or 0)
        if sources or messages:
            lines.append(f"Loaded {sources} database source(s) with {messages:,} new message(s).")
        else:
            lines.append("WhatsApp chat databases parsed successfully.")
    elif result.get("prepared"):
        lines.append("WhatsApp backups are ready. Open Conversations to browse chats.")

    return "\n".join(lines) if lines else "WhatsApp backup preparation completed."


def summarize_prepare_result(result: Dict[str, object]) -> Tuple[bool, str]:
    """Convert a prepare_whatsapp_backups result into (ready, user_message)."""
    if result.get("error"):
        return False, str(result["error"])
    if result.get("parse_error"):
        detail = str(result["parse_error"])
        if "wrong key" in detail.lower():
            key_hint = "Try entering the backup key again from Evidence Viewer → WhatsApp Key."
        else:
            key_hint = (
                "Your backup key likely worked — this is a database schema compatibility issue.\n"
                "Restart MFT-Pro and click Conversations again after updating."
            )
        return False, f"WhatsApp chats could not be parsed after decryption.\n\n{detail}\n\n{key_hint}"
    if result.get("errors") and not result.get("decrypted") and not result.get("skipped"):
        errors = [str(item) for item in (result.get("errors") or [])]
        if any("Cryptodome" in err or "wa_crypt_tools" in err for err in errors):
            return False, (
                "WhatsApp decryption libraries are not installed in this Python environment.\n\n"
                "Close MFT-Pro, open a terminal in the project folder, and run:\n"
                "  python -m pip install pycryptodomex wa-crypt-tools protobuf javaobj-py3\n\n"
                "If you use the project venv (prompt shows \"(venv)\"), run instead:\n"
                "  .\\venv\\Scripts\\python.exe -m pip install pycryptodomex wa-crypt-tools protobuf javaobj-py3\n\n"
                "Then restart MFT-Pro and open Conversations again."
            )
        if any("wrong key" in err.lower() for err in errors):
            return False, (
                "The WhatsApp backup key does not match this backup.\n\n"
                "Check on the phone:\n"
                "WhatsApp → Settings → Chats → Chat backup → "
                "End-to-end encrypted backup → view your 64-character key.\n\n"
                "The key must be from the same phone and the same encrypted backup "
                "you created before acquisition.\n\n"
                f"Detail: {errors[0]}"
            )
        if len(errors) == 1:
            return False, errors[0]
        return False, f"{len(errors)} backup files could not be decrypted. First error: {errors[0]}"
    return True, build_success_message(result)


def ensure_whatsapp_key_on_main_thread(
    case_number: str,
    device_uid: str,
    *,
    parent=None,
) -> bool:
    """Collect the backup key on the main thread when required. Returns False if cancelled."""
    evidence_root = evidence_root_for_device(case_number, device_uid)
    if evidence_root is None:
        return False
    if not has_encrypted_backups(evidence_root):
        return True
    if resolve_backup_key(evidence_root):
        return True
    if not prompt_if_needed_message(parent):
        return False
    hex_key = prompt_whatsapp_backup_key(parent)
    if not hex_key:
        return False
    save_hex_key(device_root_from_evidence(evidence_root), hex_key)
    return True


def _whatsapp_chats_already_loaded(
    case_number: str,
    device_uid: str,
    *,
    db_path: Optional[str] = None,
) -> bool:
    try:
        from core.messaging.conversation_viewer_service import ConversationViewerService

        service = ConversationViewerService(db_path)
        return service.count_conversations(case_number, device_uid, app_key="whatsapp") > 0
    except Exception:
        return False


def evidence_root_for_device(case_number: str, device_uid: str) -> Optional[Path]:
    if not case_number or not device_uid:
        return None
    path = case_manager.cases_root / case_number / "devices" / device_uid / "evidence"
    return path if path.exists() else None


class WhatsAppBackupKeyDialog(QDialog):
    """Collect the 64-character WhatsApp end-to-end backup key."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("WhatsApp Backup Key")
        self.resize(520, 260)

        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "Enter the 64-character WhatsApp backup key to decrypt local backups.\n\n"
                "Find it on the phone: WhatsApp → Settings → Chats → Chat backup → "
                "End-to-end encrypted backup → your saved key.\n\n"
                "Root is not required."
            )
        )
        self.key_input = QLineEdit(self)
        self.key_input.setPlaceholderText("64-character hexadecimal key")
        self.key_input.setMaxLength(64)
        layout.addWidget(self.key_input)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def hex_key(self) -> str:
        return self.key_input.text().strip()


def prompt_whatsapp_backup_key(parent=None) -> Optional[str]:
    dialog = WhatsAppBackupKeyDialog(parent)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    hex_key = dialog.hex_key()
    if len(hex_key) != 64:
        QMessageBox.warning(parent, "Invalid Key", "The backup key must be exactly 64 hexadecimal characters.")
        return None
    return hex_key


def prepare_whatsapp_backups(
    case_number: str,
    device_uid: str,
    *,
    parent=None,
    db_path: Optional[str] = None,
    prompt_if_needed: bool = True,
    skip_parse_if_ready: bool = False,
    progress_callback: Optional[ProgressCallback] = None,
) -> Dict[str, object]:
    """Decrypt acquired crypt backups and parse chats when a key is available."""

    def _progress(percent: int, status: str, detail: str = "") -> None:
        if progress_callback is not None:
            progress_callback(max(0, min(100, int(percent))), status, detail)

    _progress(0, "Preparing WhatsApp backups", "Checking acquired evidence")
    evidence_root = evidence_root_for_device(case_number, device_uid)
    summary: Dict[str, object] = {
        "evidence_root": str(evidence_root) if evidence_root else None,
        "prepared": False,
        "parsed": False,
    }
    if evidence_root is None:
        summary["error"] = "Evidence folder not found for this device."
        return summary

    if skip_parse_if_ready and _whatsapp_chats_already_loaded(case_number, device_uid, db_path=db_path):
        summary["prepared"] = True
        summary["parsed"] = True
        summary["skipped_parse"] = True
        _progress(100, "WhatsApp chats ready", "Existing conversations found in case database")
        return summary

    if not has_encrypted_backups(evidence_root):
        summary["prepared"] = True
        _progress(100, "No encrypted backups", "Using plain databases from acquisition")
        return summary

    key = resolve_backup_key(evidence_root)
    if key is None and prompt_if_needed:
        if prompt_if_needed_message(parent):
            hex_key = prompt_whatsapp_backup_key(parent)
            if hex_key:
                save_hex_key(device_root_from_evidence(evidence_root), hex_key)
                key = hex_key

    if key is None:
        summary["error"] = "WhatsApp backup key required to decrypt local backups."
        return summary

    _progress(8, "Decrypting WhatsApp backups", "Unlocking msgstore.db from local evidence")
    decrypt_summary = decrypt_acquired_backups(evidence_root, progress_callback=_progress)
    summary.update(decrypt_summary)

    errors = [str(item) for item in (decrypt_summary.get("errors") or [])]
    wrong_key = any("wrong key" in err.lower() for err in errors)
    if wrong_key and prompt_if_needed and parent is not None:
        retry = QMessageBox.question(
            parent,
            "WhatsApp Backup Key",
            "The saved backup key did not decrypt msgstore.db.\n\n"
            "Enter the key again from the phone?\n"
            "(WhatsApp → Settings → Chats → Chat backup → E2E encrypted backup)",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if retry == QMessageBox.Yes:
            clear_hex_key(device_root_from_evidence(evidence_root))
            hex_key = prompt_whatsapp_backup_key(parent)
            if hex_key:
                save_hex_key(device_root_from_evidence(evidence_root), hex_key)
                decrypt_summary = decrypt_acquired_backups(evidence_root, force=True, progress_callback=_progress)
                summary.update(decrypt_summary)

    summary["prepared"] = bool(decrypt_summary.get("decrypted") or decrypt_summary.get("skipped"))

    if skip_parse_if_ready and _whatsapp_chats_already_loaded(case_number, device_uid, db_path=db_path):
        summary["parsed"] = True
        summary["skipped_parse"] = True
        return summary

    if summary["prepared"]:
        try:
            _progress(60, "Parsing WhatsApp chats", "Starting chat database import…")
            engine = create_messaging_engine(db_path=db_path)
            context = ParserContext(
                case_number=case_number,
                device_uid=device_uid,
                evidence_root=str(evidence_root),
                progress_callback=_progress,
                lightweight_storage=True,
            )
            parse_result = engine.execute_parser(
                "whatsapp",
                context,
                publish_timeline=False,
            )
            summary["parsed"] = parse_result.get("sources_processed", 0) > 0
            summary["parse_result"] = parse_result
        except Exception as exc:
            summary["parsed"] = False
            summary["parse_error"] = str(exc)

    _progress(100, "WhatsApp preparation complete", build_success_message(summary))
    return summary


def enter_whatsapp_backup_key(
    case_number: str,
    device_uid: str,
    *,
    parent=None,
    db_path: Optional[str] = None,
) -> Tuple[bool, str]:
    """Let the user enter or replace the WhatsApp E2E backup key."""
    evidence_root = evidence_root_for_device(case_number, device_uid)
    if evidence_root is None:
        return False, "Evidence folder not found for this device."

    hex_key = prompt_whatsapp_backup_key(parent)
    if not hex_key:
        return False, "WhatsApp backup key entry was cancelled."

    save_hex_key(device_root_from_evidence(evidence_root), hex_key)
    result = prepare_whatsapp_backups(
        case_number,
        device_uid,
        parent=parent,
        db_path=db_path,
        prompt_if_needed=False,
        skip_parse_if_ready=False,
    )
    return summarize_prepare_result(result)


def ensure_whatsapp_backups_ready(
    case_number: str,
    device_uid: str,
    *,
    parent=None,
    db_path: Optional[str] = None,
) -> Tuple[bool, str]:
    """Return (ready, message) before opening Conversations."""
    if not ensure_whatsapp_key_on_main_thread(case_number, device_uid, parent=parent):
        return False, "WhatsApp backup key entry was cancelled."
    result = prepare_whatsapp_backups(
        case_number,
        device_uid,
        parent=parent,
        db_path=db_path,
        prompt_if_needed=False,
        skip_parse_if_ready=True,
    )
    return summarize_prepare_result(result)


def prompt_if_needed_message(parent) -> bool:
    answer = QMessageBox.question(
        parent,
        "WhatsApp Backup Key Required",
        "Encrypted WhatsApp backups were found but no decryption key is saved.\n\n"
        "Enter your 64-character E2E backup key now?",
        QMessageBox.Yes | QMessageBox.No,
        QMessageBox.Yes,
    )
    return answer == QMessageBox.Yes
