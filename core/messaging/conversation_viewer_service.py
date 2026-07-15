"""Read-only repository facade for the Conversation Viewer (Phase 5.3).

The viewer UI and tests should depend on this service -- never on SQLite
or parser modules directly.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from database.repositories.attachment_repository import AttachmentRepository
from database.repositories.conversation_repository import ConversationMemberRepository, ConversationRepository
from database.repositories.message_call_repository import MessageCallRepository
from database.repositories.message_location_repository import MessageLocationRepository
from database.repositories.message_repository import MessageRepository
from database.repositories.messaging_app_repository import MessagingAppRepository
from database.repositories.participant_repository import ParticipantRepository
from database.repositories.timeline_repository import TimelineRepository


class ConversationViewerService:
    """Repository-driven read APIs backing the forensic Conversation Viewer."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.conversation_repository = ConversationRepository(db_path)
        self.participant_repository = ParticipantRepository(db_path)
        self.member_repository = ConversationMemberRepository(db_path)
        self.message_repository = MessageRepository(db_path)
        self.attachment_repository = AttachmentRepository(db_path)
        self.call_repository = MessageCallRepository(db_path)
        self.location_repository = MessageLocationRepository(db_path)
        self.timeline_repository = TimelineRepository(db_path)
        self.messaging_app_repository = MessagingAppRepository(db_path)

    def list_apps(self) -> List[Dict[str, Any]]:
        return self.messaging_app_repository.list_all()

    def list_conversation_summaries(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        app_key: Optional[str] = None,
        conversation_type: Optional[str] = None,
        query: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        *,
        require_messages: bool = False,
        exclude_system_only: bool = False,
        cleared_only: bool = False,
        include_cleared: bool = False,
    ) -> List[Dict[str, Any]]:
        if include_cleared:
            active = self.conversation_repository.list_summaries(
                case_number=case_number,
                device_uid=device_uid,
                app_key=app_key,
                conversation_type=conversation_type,
                query=query,
                limit=limit,
                offset=offset,
                require_messages=True,
                exclude_system_only=True,
            )
            cleared_limit = 2000 if limit is None else max(limit, 500)
            cleared = self.conversation_repository.list_summaries(
                case_number=case_number,
                device_uid=device_uid,
                app_key=app_key,
                conversation_type=conversation_type,
                query=query,
                limit=cleared_limit,
                cleared_only=True,
            )
            seen = {row["conversation_id"] for row in active}
            return active + [row for row in cleared if row["conversation_id"] not in seen]
        return self.conversation_repository.list_summaries(
            case_number=case_number,
            device_uid=device_uid,
            app_key=app_key,
            conversation_type=conversation_type,
            query=query,
            limit=limit,
            offset=offset,
            require_messages=require_messages,
            exclude_system_only=exclude_system_only,
            cleared_only=cleared_only,
        )

    def count_conversations(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        app_key: Optional[str] = None,
        conversation_type: Optional[str] = None,
        query: Optional[str] = None,
        *,
        require_messages: bool = False,
        exclude_system_only: bool = False,
        cleared_only: bool = False,
        include_cleared: bool = False,
    ) -> int:
        if include_cleared:
            active = self.conversation_repository.count(
                case_number=case_number,
                device_uid=device_uid,
                app_key=app_key,
                conversation_type=conversation_type,
                query=query,
                require_messages=True,
                exclude_system_only=True,
            )
            cleared = self.conversation_repository.count(
                case_number=case_number,
                device_uid=device_uid,
                app_key=app_key,
                conversation_type=conversation_type,
                query=query,
                cleared_only=True,
            )
            return active + cleared
        return self.conversation_repository.count(
            case_number=case_number,
            device_uid=device_uid,
            app_key=app_key,
            conversation_type=conversation_type,
            query=query,
            require_messages=require_messages,
            exclude_system_only=exclude_system_only,
            cleared_only=cleared_only,
        )

    def get_conversation(self, conversation_id: int) -> Optional[Dict[str, Any]]:
        return self.conversation_repository.find_by_id(conversation_id)

    def list_participants(self, conversation_id: int) -> List[Dict[str, Any]]:
        return self.participant_repository.list_by_conversation(conversation_id)

    def list_members(self, conversation_id: int) -> List[Dict[str, Any]]:
        members = self.member_repository.list_by_conversation(conversation_id)
        participants = {row["participant_id"]: row for row in self.list_participants(conversation_id)}
        enriched: List[Dict[str, Any]] = []
        for member in members:
            participant = participants.get(member.get("participant_id"), {})
            enriched.append({**member, "participant": participant})
        return enriched

    def list_messages(
        self,
        conversation_id: int,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        order_by: str = "timestamp_utc ASC",
        **filters: Any,
    ) -> List[Dict[str, Any]]:
        return self.message_repository.filter(
            conversation_id=conversation_id,
            limit=limit,
            offset=offset,
            order_by=order_by,
            **filters,
        )

    def count_messages(self, conversation_id: int, **filters: Any) -> int:
        return self.message_repository.count(conversation_id=conversation_id, **filters)

    def get_message(self, message_id: int) -> Optional[Dict[str, Any]]:
        return self.message_repository.find_by_id(message_id)

    def list_attachments_for_message(self, message_id: int) -> List[Dict[str, Any]]:
        return self.attachment_repository.list_by_message(message_id)

    def list_attachments_for_conversation(self, conversation_id: int) -> List[Dict[str, Any]]:
        return self.attachment_repository.list_by_conversation(conversation_id)

    def list_calls_for_conversation(self, conversation_id: int) -> List[Dict[str, Any]]:
        return self.call_repository.list_by_conversation(conversation_id)

    def list_locations_for_conversation(self, conversation_id: int) -> List[Dict[str, Any]]:
        return self.location_repository.list_by_conversation(conversation_id)

    def search_participants(self, case_number: str, query: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.participant_repository.search(case_number, query, device_uid=device_uid)

    def search_attachments(
        self,
        case_number: str,
        query: str,
        device_uid: Optional[str] = None,
        limit: Optional[int] = 50,
    ) -> List[Dict[str, Any]]:
        return self.attachment_repository.search_by_filename(case_number, query, device_uid=device_uid, limit=limit)

    def find_timeline_event_for_message(self, app_key: str, conversation_id: int, external_message_id: str) -> Optional[Dict[str, Any]]:
        dedup_key = f"messaging:{app_key}:{conversation_id}:{external_message_id}"
        return self.timeline_repository.find_by_dedup_key(dedup_key)

    def find_timeline_event(self, dedup_key: str) -> Optional[Dict[str, Any]]:
        return self.timeline_repository.find_by_dedup_key(dedup_key)

    def list_timeline_events_for_conversation(
        self,
        case_number: str,
        device_uid: Optional[str],
        conversation_id: int,
        app_key: str,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        prefix = f"messaging:{app_key}:{conversation_id}:"
        conn = self.timeline_repository._connect()
        try:
            if device_uid:
                rows = conn.execute(
                    """
                    SELECT * FROM timeline_events
                    WHERE case_number = ? AND device_uid = ? AND dedup_key LIKE ?
                    ORDER BY event_timestamp_utc ASC
                    LIMIT ?
                    """,
                    (case_number, device_uid, f"{prefix}%", limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM timeline_events
                    WHERE case_number = ? AND dedup_key LIKE ?
                    ORDER BY event_timestamp_utc ASC
                    LIMIT ?
                    """,
                    (case_number, f"{prefix}%", limit),
                ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    @staticmethod
    def parse_metadata_json(metadata_json: Optional[str]) -> Dict[str, Any]:
        if not metadata_json:
            return {}
        try:
            payload = json.loads(metadata_json)
        except (TypeError, ValueError):
            return {}
        return payload if isinstance(payload, dict) else {}

    def build_conversation_export_payload(self, conversation_id: int) -> Dict[str, Any]:
        conversation = self.get_conversation(conversation_id) or {}
        participants = self.list_participants(conversation_id)
        members = self.list_members(conversation_id)
        messages = self.list_messages(conversation_id)
        attachments = self.list_attachments_for_conversation(conversation_id)
        calls = self.list_calls_for_conversation(conversation_id)
        locations = self.list_locations_for_conversation(conversation_id)
        participant_map = {row["participant_id"]: row for row in participants}
        enriched_messages: List[Dict[str, Any]] = []
        for message in messages:
            sender = participant_map.get(message.get("sender_participant_id"))
            reply_target = None
            if message.get("reply_to_message_id"):
                reply_target = self.get_message(int(message["reply_to_message_id"]))
            enriched_messages.append(
                {
                    **message,
                    "sender_display_name": (sender or {}).get("display_name"),
                    "reply_to_external_message_id": (reply_target or {}).get("external_message_id"),
                    "reply_to_body": (reply_target or {}).get("body"),
                    "attachments": self.list_attachments_for_message(message["message_id"]),
                }
            )
        return {
            "conversation": conversation,
            "participants": participants,
            "members": members,
            "messages": enriched_messages,
            "attachments": attachments,
            "calls": calls,
            "locations": locations,
        }
