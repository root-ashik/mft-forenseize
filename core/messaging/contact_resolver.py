"""Resolve WhatsApp IDs and phone numbers to human-readable contact names."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional

_DIGITS_RE = re.compile(r"\d+")


def _digits_only(value: Optional[str]) -> str:
    if not value:
        return ""
    return "".join(_DIGITS_RE.findall(str(value)))


def _is_numeric_label(value: Optional[str]) -> bool:
    text = (value or "").strip()
    if not text:
        return True
    stripped = text.replace("@", "").replace(".", "").replace("_", "").replace("-", "").replace(" ", "").replace("+", "")
    return stripped.isdigit()


def _format_phone_display(digits: str) -> str:
    """Format a digit string for display when no contact name exists."""
    if not digits:
        return digits
    if len(digits) == 12 and digits.startswith("91"):
        return f"+91 {digits[2:7]} {digits[7:]}"
    if len(digits) == 11 and digits.startswith("1"):
        return f"+1 ({digits[1:4]}) {digits[4:7]}-{digits[7:]}"
    if len(digits) == 10:
        return f"+91 {digits[:5]} {digits[5:]}"
    if len(digits) > 10:
        return f"+{digits}"
    return digits


def _parse_contacts_file(path: Path) -> Dict[str, str]:
    """Parse acquired Android contacts provider dump into digit-key -> name."""
    if not path.is_file():
        return {}
    return _parse_contacts_file_from_text(path.read_text(encoding="utf-8", errors="replace"))


def _load_device_phone_names(evidence_root: Path) -> Dict[str, str]:
    """Load phone->name map from all standard contact evidence files."""
    from core.device.contacts_loader import load_device_contacts

    mapping: Dict[str, str] = {}
    for contact in load_device_contacts(evidence_root):
        label = (contact.display_name or "").strip()
        if not label or _is_numeric_label(label):
            continue
        digits = _digits_only(contact.phone_number)
        if not digits:
            continue
        mapping[digits] = label
        if len(digits) > 10:
            mapping[digits[-10:]] = label
    return mapping


def _load_lid_display_names(evidence_root: Path) -> Dict[str, str]:
    """Load WhatsApp saved names from msgstore ``lid_display_name`` (+ phone via jid_map)."""
    names: Dict[str, str] = {}
    for db_path in evidence_root.rglob("msgstore.db"):
        if "decrypted" not in db_path.parts:
            continue
        try:
            conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "lid_display_name" not in tables or "jid" not in tables:
                conn.close()
                continue
            has_map = "jid_map" in tables
            if has_map:
                query = """
                    SELECT lid.user AS lid_user,
                           phone.user AS phone_user,
                           ld.display_name,
                           ld.username
                    FROM lid_display_name ld
                    JOIN jid lid ON lid._id = ld.lid_row_id
                    LEFT JOIN jid_map jm ON jm.lid_row_id = lid._id
                    LEFT JOIN jid phone ON phone._id = jm.jid_row_id
                    WHERE COALESCE(ld.display_name, ld.username) IS NOT NULL
                      AND TRIM(COALESCE(ld.display_name, ld.username)) != ''
                """
            else:
                query = """
                    SELECT j.user AS lid_user,
                           NULL AS phone_user,
                           ld.display_name,
                           ld.username
                    FROM lid_display_name ld
                    JOIN jid j ON j._id = ld.lid_row_id
                    WHERE COALESCE(ld.display_name, ld.username) IS NOT NULL
                      AND TRIM(COALESCE(ld.display_name, ld.username)) != ''
                """
            for row in conn.execute(query).fetchall():
                label = (row["display_name"] or row["username"] or "").strip()
                if not label or _is_numeric_label(label):
                    continue
                lid_user = str(row["lid_user"] or "").strip()
                phone_user = str(row["phone_user"] or "").strip()
                if lid_user:
                    names[lid_user] = label
                    names[f"{lid_user}@lid"] = label
                if phone_user:
                    names[phone_user] = label
                    names[f"{phone_user}@s.whatsapp.net"] = label
                    digits = _digits_only(phone_user)
                    if digits:
                        names[digits] = label
                        if len(digits) > 10:
                            names[digits[-10:]] = label
            conn.close()
        except sqlite3.Error:
            continue
    return names


def _load_whatsapp_jid_labels(evidence_root: Path) -> Dict[str, str]:
    """Best-effort labels from decrypted msgstore jid rows (subjects / chat names)."""
    labels: Dict[str, str] = {}
    for db_path in evidence_root.rglob("msgstore.db"):
        if "decrypted" not in db_path.parts:
            continue
        try:
            conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "jid" not in tables or "chat" not in tables:
                conn.close()
                continue
            jid_cols = {row[1] for row in conn.execute("PRAGMA table_info(jid)")}
            chat_cols = {row[1] for row in conn.execute("PRAGMA table_info(chat)")}
            jid_expr = "raw_string" if "raw_string" in jid_cols else "user"
            subject_expr = "subject" if "subject" in chat_cols else None
            if subject_expr:
                query = f"""
                    SELECT j.{jid_expr} AS jid, c.{subject_expr} AS subject
                    FROM chat c
                    LEFT JOIN jid j ON c.jid_row_id = j._id
                    WHERE c.{subject_expr} IS NOT NULL AND TRIM(c.{subject_expr}) != ''
                """
                for row in conn.execute(query).fetchall():
                    jid, subject = row[0], row[1]
                    if not jid or not subject:
                        continue
                    user = str(jid).split("@", 1)[0]
                    if user:
                        labels[user] = str(subject).strip()
            conn.close()
        except sqlite3.Error:
            continue
    return labels


def _load_wa_contact_names(evidence_root: Path) -> Dict[str, str]:
    """Load saved names from decrypted ``wa.db`` and any plain copies on disk."""
    from core.messaging.wa_contact_loader import load_wa_contact_names

    return load_wa_contact_names(evidence_root)


def _load_live_device_contacts(evidence_root: Optional[Path] = None) -> Dict[str, str]:
    """Best-effort refresh from a connected device contacts provider."""
    try:
        from core.adb_manager import is_device_connected, run_adb
    except Exception:
        return {}
    if not is_device_connected():
        return {}
    try:
        output = run_adb(["shell", "content", "query", "--uri", "content://contacts/phones/"])
        mapping = _parse_contacts_file_from_text(output)
        if mapping and evidence_root is not None:
            live_path = Path(evidence_root) / "contacts" / "live_contacts.txt"
            try:
                live_path.parent.mkdir(parents=True, exist_ok=True)
                live_path.write_text(output or "", encoding="utf-8")
            except OSError:
                pass
        return mapping
    except Exception:
        return {}


def _parse_contacts_file_from_text(text: str) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    for line in (text or "").splitlines():
        if not line.startswith("Row:"):
            continue
        display_match = re.search(r"display_name=([^,]+)", line)
        name_match = re.search(r"name=([^,]+)", line)
        number_match = re.search(r"number=([^,]+)", line)
        data1_match = re.search(r"data1=([^,]+)", line)
        data4_match = re.search(r"data4=([^,]+)", line)
        display = (display_match.group(1) if display_match else "").strip()
        name = (name_match.group(1) if name_match else "").strip()
        number = (number_match.group(1) if number_match else "").strip()
        if not number:
            number = (data1_match.group(1) if data1_match else "").strip()
        if not number or number.upper() == "NULL":
            number = (data4_match.group(1) if data4_match else "").strip()
        label = display or name
        if not label or label.upper() == "NULL":
            continue
        digits = _digits_only(number)
        if not digits:
            continue
        mapping[digits] = label
        if len(digits) > 10:
            mapping[digits[-10:]] = label
    return mapping


def _load_conversation_display_names(db_path: Optional[str], case_number: str, device_uid: Optional[str]) -> Dict[str, str]:
    """Reuse human-readable conversation titles across related chats."""
    if not db_path:
        return {}
    from database.mft_database import MFTDatabase

    db = MFTDatabase(db_path)
    conn = db._connect()
    try:
        clauses = ["case_number = ?", "app_key = 'whatsapp'"]
        params: list[Any] = [case_number]
        if device_uid:
            clauses.append("device_uid = ?")
            params.append(device_uid)
        rows = conn.execute(
            f"""
            SELECT external_conversation_id, conversation_name
            FROM conversations
            WHERE {' AND '.join(clauses)}
            """,
            params,
        ).fetchall()
    finally:
        conn.close()
    names: Dict[str, str] = {}
    for row in rows:
        external = (row[0] or "").strip()
        label = (row[1] or "").strip()
        if not external or not label or _is_numeric_label(label):
            continue
        user = external.split("@", 1)[0]
        names[user] = label
        names[external] = label
    return names


def _load_lid_to_phone_map(evidence_root: Path) -> Dict[str, str]:
    """Map WhatsApp LID user ids to phone digits via msgstore jid_map."""
    mapping: Dict[str, str] = {}
    for db_path in evidence_root.rglob("msgstore.db"):
        if "decrypted" not in db_path.parts:
            continue
        try:
            conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "jid_map" not in tables or "jid" not in tables:
                conn.close()
                continue
            query = """
                SELECT lid.user AS lid_user, phone.user AS phone_user
                FROM jid lid
                JOIN jid_map jm ON jm.lid_row_id = lid._id
                JOIN jid phone ON phone._id = jm.jid_row_id
                WHERE lid.server = 'lid' AND phone.server = 's.whatsapp.net'
            """
            for row in conn.execute(query).fetchall():
                lid_user, phone_user = row[0], row[1]
                if not lid_user or not phone_user:
                    continue
                phone_digits = _digits_only(str(phone_user))
                if phone_digits:
                    mapping[str(lid_user)] = phone_digits
            conn.close()
        except sqlite3.Error:
            continue
    return mapping


class ContactResolver:
    """Merge device contacts, LID mappings, chat subjects, and participant rows into display names."""

    def __init__(
        self,
        *,
        case_number: str,
        device_uid: Optional[str],
        evidence_root: Optional[Path | str] = None,
        db_path: Optional[str] = None,
    ) -> None:
        self.case_number = case_number
        self.device_uid = device_uid
        self.evidence_root = Path(evidence_root) if evidence_root else None
        self.db_path = db_path
        self._phone_names: Dict[str, str] = {}
        self._jid_labels: Dict[str, str] = {}
        self._lid_to_phone: Dict[str, str] = {}
        self._lid_display_names: Dict[str, str] = {}
        self._wa_names: Dict[str, str] = {}
        self._telegram_names: Dict[str, str] = {}
        self._participant_names: Dict[str, str] = {}
        self._loaded = False

    def reload(self) -> None:
        """Drop cached lookups so the next resolve re-reads evidence and live device data."""
        self._phone_names = {}
        self._jid_labels = {}
        self._lid_to_phone = {}
        self._lid_display_names = {}
        self._wa_names = {}
        self._telegram_names = {}
        self._participant_names = {}
        self._loaded = False

    def load(self) -> None:
        if self._loaded:
            return
        if self.evidence_root and self.evidence_root.exists():
            self._phone_names = _load_device_phone_names(self.evidence_root)
            contacts_path = self.evidence_root / "contacts" / "contacts.txt"
            self._phone_names.update(_parse_contacts_file(contacts_path))
            phones_path = self.evidence_root / "contacts" / "contacts_phones.txt"
            self._phone_names.update(_parse_contacts_file_from_text(phones_path.read_text(encoding="utf-8", errors="replace")) if phones_path.is_file() else {})
            live_contacts_path = self.evidence_root / "contacts" / "live_contacts.txt"
            self._phone_names.update(_parse_contacts_file(live_contacts_path))
            self._phone_names.update(_load_live_device_contacts(self.evidence_root))
            self._jid_labels = _load_whatsapp_jid_labels(self.evidence_root)
            self._wa_names = _load_wa_contact_names(self.evidence_root)
            self._lid_to_phone = _load_lid_to_phone_map(self.evidence_root)
            self._lid_display_names = _load_lid_display_names(self.evidence_root)
            self._wa_names.update(self._lid_display_names)
            from core.messaging.telegram_contact_loader import load_telegram_contact_names

            self._telegram_names = load_telegram_contact_names(self.evidence_root)
        self._participant_names = self._load_participant_names()
        self._wa_names.update(_load_conversation_display_names(self.db_path, self.case_number, self.device_uid))
        self._loaded = True

    def _load_participant_names(self) -> Dict[str, str]:
        from database.mft_database import MFTDatabase

        db = MFTDatabase(self.db_path)
        conn = db._connect()
        try:
            clauses = ["c.case_number = ?"]
            params: list[Any] = [self.case_number]
            if self.device_uid:
                clauses.append("c.device_uid = ?")
                params.append(self.device_uid)
            rows = conn.execute(
                f"""
                SELECT p.profile_identifier, p.display_name, p.username, p.phone
                FROM participants p
                JOIN conversations c ON c.conversation_id = p.conversation_id
                WHERE {' AND '.join(clauses)}
                """,
                params,
            ).fetchall()
        finally:
            conn.close()

        names: Dict[str, str] = {}
        for row in rows:
            profile = (row[0] or "").strip()
            for candidate in (row[1], row[2], row[3]):
                label = (candidate or "").strip()
                if not label or _is_numeric_label(label) or label.lower() == "self":
                    continue
                if profile:
                    names[profile] = label
                digits = _digits_only(profile)
                if digits:
                    names[digits] = label
        return names

    def _phone_for_identifier(self, identifier: Optional[str]) -> Optional[str]:
        user = (identifier or "").split("@", 1)[0].strip()
        if not user:
            return None
        if user in self._lid_to_phone:
            return self._lid_to_phone[user]
        digits = _digits_only(user)
        if digits and not user.endswith("@lid") and len(digits) <= 15 and digits.startswith(("91", "1")):
            return digits
        return digits if digits else None

    def _lookup_phone(self, digits: str) -> Optional[str]:
        if not digits:
            return None
        if digits in self._phone_names:
            return self._phone_names[digits]
        if len(digits) > 10 and digits[-10:] in self._phone_names:
            return self._phone_names[digits[-10:]]
        return None

    def resolve_identifier_name(self, identifier: Optional[str]) -> Optional[str]:
        """Resolve a WhatsApp jid, lid, or phone id to a display name."""
        self.load()
        user = (identifier or "").split("@", 1)[0].strip()
        if not user or user.lower() == "self":
            return None
        if user in self._lid_display_names and not _is_numeric_label(self._lid_display_names[user]):
            return self._lid_display_names[user]
        phone_digits = self._phone_for_identifier(identifier)
        if phone_digits:
            for key in (phone_digits, phone_digits[-10:] if len(phone_digits) > 10 else ""):
                if key and key in self._wa_names:
                    return self._wa_names[key]
        if user in self._jid_labels and not _is_numeric_label(self._jid_labels[user]):
            return self._jid_labels[user]
        if user in self._participant_names:
            return self._participant_names[user]
        if identifier and str(identifier).startswith("tg-"):
            tg_key = str(identifier).strip()
            if tg_key in self._telegram_names:
                return self._telegram_names[tg_key]
        if user in self._telegram_names:
            return self._telegram_names[user]
        if user in self._wa_names:
            return self._wa_names[user]
        phone_digits = self._phone_for_identifier(identifier)
        if phone_digits:
            phone_name = self._lookup_phone(phone_digits)
            if phone_name:
                return phone_name
            wa_name = self._wa_names.get(phone_digits) or (
                self._wa_names.get(phone_digits[-10:]) if len(phone_digits) > 10 else None
            )
            if wa_name:
                return wa_name
            if user in self._lid_to_phone or str(identifier or "").endswith("@lid"):
                return _format_phone_display(phone_digits)
        return None

    def resolve_conversation_name(self, summary: Dict[str, Any]) -> str:
        self.load()
        subject = (summary.get("conversation_name") or "").strip()
        external = (summary.get("external_conversation_id") or "").strip()
        app_key = (summary.get("app_key") or "").strip()

        if subject and not _is_numeric_label(subject):
            return subject

        if app_key.startswith("telegram") and external.startswith("tg-"):
            if external in self._telegram_names:
                return self._telegram_names[external]
            uid = external.removeprefix("tg-")
            if uid in self._telegram_names:
                return self._telegram_names[uid]

        for candidate in (external, subject):
            resolved = self.resolve_identifier_name(candidate)
            if resolved:
                return resolved

        user = external.split("@", 1)[0] if external else ""
        if user and user in self._lid_display_names:
            return self._lid_display_names[user]
        if user and user in self._jid_labels:
            return self._jid_labels[user]
        if user in self._participant_names:
            return self._participant_names[user]
        if user in self._wa_names:
            return self._wa_names[user]
        phone_digits = self._phone_for_identifier(external or subject)
        if phone_digits and (_is_numeric_label(subject) or _is_numeric_label(user)):
            return _format_phone_display(phone_digits)
        if subject:
            return subject
        return user or external or "Conversation"

    def resolve_participant_name(
        self,
        participant: Optional[Dict[str, Any]],
        *,
        from_me: bool = False,
    ) -> str:
        self.load()
        if from_me:
            return "You"
        if not participant:
            return "Contact"
        profile = (participant.get("profile_identifier") or "").strip()
        if profile.lower() == "self":
            return "You"
        for candidate in (
            participant.get("display_name"),
            participant.get("username"),
            participant.get("phone"),
        ):
            label = (candidate or "").strip()
            if label and not _is_numeric_label(label) and label.lower() != "self":
                return label

        for candidate in (profile, participant.get("phone")):
            resolved = self.resolve_identifier_name(candidate)
            if resolved:
                return resolved
        if profile in self._wa_names:
            return self._wa_names[profile]

        return profile or "Contact"
