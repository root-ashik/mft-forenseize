"""Repository-backed search for recovered WhatsApp conversations."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.messaging.search import MessagingSearch


class ChatRecoverySearch:
    """Search facade over existing messaging repositories (no SQL in UI)."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self._search = MessagingSearch(db_path)

    def keyword(self, case_number: str, query: str, *, device_uid: Optional[str] = None, app_key: str = "whatsapp") -> List[Dict[str, Any]]:
        return self._search.search_messages(case_number=case_number, device_uid=device_uid, app_key=app_key, query=query)

    def conversation(self, case_number: str, query: str, *, device_uid: Optional[str] = None, app_key: str = "whatsapp") -> List[Dict[str, Any]]:
        return self._search.search_conversations(case_number, device_uid=device_uid, app_key=app_key, query=query)

    def participant(self, case_number: str, query: str, *, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self._search.search_participants(case_number, query, device_uid=device_uid)

    def attachment(self, case_number: str, query: str, *, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self._search.attachment_repository.search_by_filename(case_number, query, device_uid=device_uid)

    def by_date(
        self,
        case_number: str,
        *,
        date_from: str,
        date_to: str,
        device_uid: Optional[str] = None,
        app_key: str = "whatsapp",
    ) -> List[Dict[str, Any]]:
        return self._search.search_messages(
            case_number=case_number,
            device_uid=device_uid,
            app_key=app_key,
            date_from=date_from,
            date_to=date_to,
        )

    def by_message_type(
        self,
        case_number: str,
        message_type: str,
        *,
        device_uid: Optional[str] = None,
        app_key: str = "whatsapp",
    ) -> List[Dict[str, Any]]:
        rows = self._search.search_messages(case_number=case_number, device_uid=device_uid, app_key=app_key)
        return [row for row in rows if row.get("message_type") == message_type]

    def by_evidence(self, case_number: str, evidence_id: int, *, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self._search.search_messages(case_number=case_number, device_uid=device_uid, evidence_id=evidence_id)
