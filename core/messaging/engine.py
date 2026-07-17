"""Public facade for the Messaging Framework (Phase 5.1).

``MessagingEngine`` is the single entry point parsers and future UI modules
should depend on: register a parser, execute it against acquired evidence,
store normalized conversations/messages/participants/attachments, and
publish timeline events into the existing Timeline Engine -- never into a
separate messaging-specific timeline.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Type

from core.messaging.app_registry import MessagingAppRegistry
from core.messaging.conversation_builder import ConversationBuilder, StoredMessagingResult
from core.messaging.parser_base import MessagingParser, ParsedMessagingData, ParsedTimelineEvent, ParserContext, ParserSource
from core.messaging.search import MessagingSearch
from core.timeline.models import SEVERITY_INFO, TimelineEvent
from database.repositories.conversation_repository import ConversationRepository
from database.repositories.message_repository import MessageRepository
from database.repositories.messaging_app_repository import MessagingAppRepository
from database.repositories.participant_repository import ParticipantRepository
from database.repositories.timeline_repository import TimelineRepository
from database.mft_database import resolve_db_path


class MessagingEngine:
    """Register parsers, execute them, persist results, and publish timeline events."""

    def __init__(self, db_path: Optional[str] = None, registry: Optional[MessagingAppRegistry] = None) -> None:
        db_path = resolve_db_path(db_path)
        self.db_path = db_path
        self.registry = registry or MessagingAppRegistry()
        self.messaging_app_repository = MessagingAppRepository(db_path)
        self.conversation_builder = ConversationBuilder(db_path)
        self.search = MessagingSearch(db_path)
        from core.messaging.analytics import MessagingAnalytics
        from core.messaging.search_engine import UnifiedMessagingSearchEngine

        self.unified_search = UnifiedMessagingSearchEngine(db_path)
        self.analytics = MessagingAnalytics(db_path)
        self.timeline_repository = TimelineRepository(db_path)

        self.conversation_repository = ConversationRepository(db_path)
        self.participant_repository = ParticipantRepository(db_path)
        self.message_repository = MessageRepository(db_path)

    # -- parser registration -----------------------------------------------

    def register_parser(self, parser: MessagingParser | Type[MessagingParser]) -> MessagingParser:
        """Register a parser in memory and persist its app metadata row."""
        instance = self.registry.register(parser)
        package_name = instance.package_names[0] if getattr(instance, "package_names", None) else None
        self.messaging_app_repository.register(instance.app_key, instance.display_name, package_name)
        return instance

    def unregister_parser(self, app_key: str) -> None:
        self.registry.unregister(app_key)

    def list_registered_parsers(self) -> List[MessagingParser]:
        return self.registry.list_registered()

    # -- parser execution --------------------------------------------------

    def discover(self, app_key: str, context: ParserContext) -> List[ParserSource]:
        parser = self._require_parser(app_key)
        return parser.discover(context)

    def validate(self, app_key: str, context: ParserContext, source: ParserSource) -> bool:
        parser = self._require_parser(app_key)
        return parser.validate(context, source)

    def parse(self, app_key: str, context: ParserContext, source: ParserSource) -> ParsedMessagingData:
        parser = self._require_parser(app_key)
        if not parser.validate(context, source):
            raise ValueError(f"Parser source is not valid for app '{app_key}': {source.path}")
        return parser.parse(context, source)

    def execute_parser(
        self,
        app_key: str,
        context: ParserContext,
        source: Optional[ParserSource] = None,
        publish_timeline: bool = True,
    ) -> Dict[str, Any]:
        """Discover (if needed), parse, store, and optionally publish timeline events for one app."""
        parser = self._require_parser(app_key)
        progress = context.progress_callback
        parser_label = getattr(parser, "display_name", app_key)

        def _emit(percent: int, status: str, detail: str = "") -> None:
            if progress is not None:
                progress(max(0, min(100, int(percent))), status, detail)

        _emit(64, f"Parsing {parser_label}", "Discovering chat databases…")
        sources = [source] if source is not None else parser.discover(context)
        if not sources:
            return {"app_key": app_key, "sources_processed": 0, "new_messages": 0, "timeline_events": 0}

        _emit(66, f"Parsing {parser_label}", f"Found {len(sources)} database source(s)")

        total_new_messages = 0
        total_timeline_events = 0
        stored_results: List[StoredMessagingResult] = []
        all_warnings: List[str] = []

        for index, candidate in enumerate(sources):
            if not parser.validate(context, candidate):
                continue
            source_label = Path(candidate.path).name
            _emit(
                68 + int(18 * index / max(1, len(sources))),
                f"Parsing {parser_label}",
                f"Reading {source_label} ({index + 1}/{len(sources)})",
            )
            parsed_data = parser.parse(context, candidate)
            all_warnings.extend(parsed_data.warnings)
            total_messages = sum(len(item.messages) for item in parsed_data.conversations)

            def _storage_progress(saved: int, total: int, detail: str) -> None:
                fraction = min(1.0, saved / max(total, 1))
                _emit(
                    86 + int(7 * fraction),
                    f"Saving {parser_label} chats",
                    detail,
                )

            _emit(
                86,
                f"Saving {parser_label} chats",
                f"Storing {total_messages:,} messages from {source_label}",
            )
            stored = self.store_parsed_data(
                parsed_data,
                lightweight=context.lightweight_storage,
                progress_callback=_storage_progress if total_messages else None,
            )
            stored_results.append(stored)
            total_new_messages += stored.new_messages
            if publish_timeline:
                total_timeline_events += self.publish_timeline_events(stored, context, parsed_data)

        _emit(94, f"Finalizing {parser_label}", f"Indexed {total_new_messages:,} new message(s)")
        return {
            "app_key": app_key,
            "sources_processed": len(stored_results),
            "new_messages": total_new_messages,
            "timeline_events": total_timeline_events,
            "warnings": all_warnings,
            "stored": stored_results,
        }

    # -- storage -----------------------------------------------------------

    def store_parsed_data(
        self,
        parsed_data: ParsedMessagingData,
        *,
        lightweight: bool = False,
        progress_callback: Optional[Any] = None,
    ) -> StoredMessagingResult:
        """Persist parser output via :class:`~core.messaging.conversation_builder.ConversationBuilder`."""
        return self.conversation_builder.store(
            parsed_data,
            lightweight=lightweight,
            progress_callback=progress_callback,
        )

    # -- timeline integration ----------------------------------------------

    def publish_timeline_events(
        self,
        stored: StoredMessagingResult,
        context: ParserContext,
        parsed_data: Optional[ParsedMessagingData] = None,
    ) -> int:
        """Insert messaging events into the existing ``timeline_events`` table."""
        events: List[TimelineEvent] = []
        for conversation_result in stored.conversations:
            app_key = conversation_result.conversation.get("app_key", "messaging")
            conversation_name = conversation_result.conversation.get("conversation_name") or "Conversation"
            conversation_id = conversation_result.conversation.get("conversation_id")
            for message in conversation_result.messages:
                message_id = message.get("message_id")
                if message_id is None:
                    continue
                external_id = message.get("external_message_id") or str(message_id)
                metadata = message.get("metadata_json")
                message_metadata: Dict[str, Any] = {}
                if isinstance(metadata, str) and metadata:
                    try:
                        import json

                        message_metadata = json.loads(metadata)
                    except json.JSONDecodeError:
                        message_metadata = {}
                elif isinstance(metadata, dict):
                    message_metadata = metadata

                event_type = message_metadata.get("timeline_event_type") or (
                    "message_sent" if message_metadata.get("from_me", True) else "message_received"
                )
                body_preview = (message.get("body") or "")[:120]
                events.append(
                    TimelineEvent(
                        case_number=context.case_number,
                        device_uid=context.device_uid,
                        case_id=context.case_id,
                        device_id=context.device_id,
                        evidence_id=message.get("evidence_id"),
                        event_timestamp_utc=message["timestamp_utc"],
                        source="messaging",
                        collector_name=app_key,
                        artifact_type="message",
                        category="Messaging",
                        event_type=event_type,
                        title=self._timeline_title(event_type, conversation_name),
                        description=body_preview or None,
                        severity=SEVERITY_INFO,
                        metadata={
                            "message_id": message_id,
                            "conversation_id": conversation_id,
                            "app_key": app_key,
                            "message_type": message.get("message_type"),
                            "external_message_id": external_id,
                        },
                        dedup_key=f"messaging:{app_key}:{conversation_id}:{external_id}",
                    )
                )

        if parsed_data is not None:
            for supplement in parsed_data.timeline_events:
                events.append(self._timeline_event_from_parsed(supplement, context))

        if not events:
            return 0
        return self.timeline_repository.bulk_insert_events([event.to_fields() for event in events])

    @staticmethod
    def _timeline_title(event_type: str, conversation_name: str) -> str:
        mapping = {
            "message_sent": f"Message sent in {conversation_name}",
            "message_received": f"Message received in {conversation_name}",
            "message_edited": f"Message edited in {conversation_name}",
            "message_starred": f"Message starred in {conversation_name}",
            "group_created": f"Group created: {conversation_name}",
            "participant_joined": f"Participant joined {conversation_name}",
            "participant_added": f"Participant added to {conversation_name}",
            "participant_removed": f"Participant removed from {conversation_name}",
            "participant_left": f"Participant left {conversation_name}",
            "channel_created": f"Channel created: {conversation_name}",
            "call_started": "Call started",
            "call_ended": "Call ended",
            "call_missed": "Missed call",
            "location_shared": "Location shared",
            "attachment_sent": "Attachment sent",
            "reaction_added": "Reaction added",
            "poll_created": "Poll created",
            "view_once_media": "View-once media shared",
        }
        return mapping.get(event_type, f"Messaging event in {conversation_name}")

    @staticmethod
    def _timeline_event_from_parsed(supplement: ParsedTimelineEvent, context: ParserContext) -> TimelineEvent:
        return TimelineEvent(
            case_number=context.case_number,
            device_uid=context.device_uid,
            case_id=context.case_id,
            device_id=context.device_id,
            evidence_id=supplement.evidence_id,
            event_timestamp_utc=supplement.event_timestamp_utc,
            source="messaging",
            collector_name=supplement.metadata.get("app_key", "whatsapp"),
            artifact_type=supplement.artifact_type,
            category=supplement.category,
            event_type=supplement.event_type,
            title=supplement.title,
            description=supplement.description,
            severity=SEVERITY_INFO,
            metadata=dict(supplement.metadata),
            dedup_key=supplement.dedup_key,
        )

    # -- repository facades (read APIs) ------------------------------------

    def list_apps(self) -> List[Dict[str, Any]]:
        return self.messaging_app_repository.list_all()

    def list_conversations(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        app_key: Optional[str] = None,
        **filters: Any,
    ) -> List[Dict[str, Any]]:
        return self.conversation_repository.filter(
            case_number=case_number, device_uid=device_uid, app_key=app_key, **filters
        )

    def list_participants(self, conversation_id: int) -> List[Dict[str, Any]]:
        return self.participant_repository.list_by_conversation(conversation_id)

    def list_messages(
        self,
        conversation_id: int,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        return self.message_repository.list_by_conversation(conversation_id, limit=limit, offset=offset)

    def _require_parser(self, app_key: str) -> MessagingParser:
        parser = self.registry.get(app_key)
        if parser is None:
            raise KeyError(f"No MessagingParser registered for app_key '{app_key}'")
        return parser
