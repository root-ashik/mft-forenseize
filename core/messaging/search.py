"""Repository-backed search facade for the messaging framework.

No UI dependency -- future Conversation Viewer, reports, and AI modules
should call :class:`MessagingSearch` instead of constructing SQL directly.
Every dimension from the Phase 5.1 spec (conversation, participant,
message text, application, date, attachment, evidence ID) maps to one or
more existing repository ``filter()``/``search()`` methods.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from database.repositories.attachment_repository import AttachmentRepository
from database.repositories.conversation_repository import ConversationRepository
from database.repositories.message_repository import MessageRepository
from database.repositories.participant_repository import ParticipantRepository


class MessagingSearch:
    """Unified search entry point over messaging repositories."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.conversation_repository = ConversationRepository(db_path)
        self.participant_repository = ParticipantRepository(db_path)
        self.message_repository = MessageRepository(db_path)
        self.attachment_repository = AttachmentRepository(db_path)

    def search_conversations(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        app_key: Optional[str] = None,
        query: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        return self.conversation_repository.filter(
            case_number=case_number,
            device_uid=device_uid,
            app_key=app_key,
            query=query,
            limit=limit,
            offset=offset,
        )

    def search_participants(
        self,
        case_number: str,
        query: str,
        device_uid: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        return self.participant_repository.search(case_number, query, device_uid=device_uid)

    def search_messages(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        conversation_id: Optional[int] = None,
        app_key: Optional[str] = None,
        participant_id: Optional[int] = None,
        query: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        has_attachment: Optional[bool] = None,
        evidence_id: Optional[int] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        order_by: str = "timestamp_utc DESC",
    ) -> List[Dict[str, Any]]:
        sender_participant_id = participant_id
        return self.message_repository.filter(
            case_number=case_number,
            device_uid=device_uid,
            conversation_id=conversation_id,
            app_key=app_key,
            sender_participant_id=sender_participant_id,
            query=query,
            date_from=date_from,
            date_to=date_to,
            has_attachment=has_attachment,
            evidence_id=evidence_id,
            limit=limit,
            offset=offset,
            order_by=order_by,
        )

    def count_messages(self, **filters: Any) -> int:
        return self.message_repository.count(**filters)

    def find_attachments_for_message(self, message_id: int) -> List[Dict[str, Any]]:
        return self.attachment_repository.list_by_message(message_id)

    def find_attachments_by_evidence(self, evidence_id: int) -> Optional[Dict[str, Any]]:
        return self.attachment_repository.find_by_evidence_id(evidence_id)
