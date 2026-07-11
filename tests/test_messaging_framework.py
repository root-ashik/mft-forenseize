"""Phase 5.1: Messaging Framework foundation tests.

Uses a stub parser that returns in-memory :mod:`core.messaging.models`
objects -- no SQLite/application database parsing. Every test uses an
isolated temp-file-backed database (``db_path=``).
"""

import tempfile
import unittest
from pathlib import Path
from typing import List

from core.evidence.manager import EvidenceManager
from core.messaging.conversation_builder import ConversationBuilder
from core.messaging.engine import MessagingEngine
from core.messaging.models import (
    CONVERSATION_GROUP,
    Attachment,
    Conversation,
    Message,
    Participant,
)
from core.messaging.parser_base import MessagingParser, ParsedConversation, ParsedMessagingData, ParserContext, ParserSource
from core.messaging.search import MessagingSearch
from database.repositories.attachment_repository import AttachmentRepository
from database.repositories.conversation_repository import ConversationRepository
from database.repositories.message_repository import MessageRepository
from database.repositories.participant_repository import ParticipantRepository
from database.repositories.timeline_repository import TimelineRepository


class _StubMessagingParser(MessagingParser):
    """Test-only parser -- never reads SQLite or application databases."""

    app_key = "stub_chat"
    display_name = "Stub Chat"
    package_names = ("com.example.stub",)

    def discover(self, context: ParserContext) -> List[ParserSource]:
        return [ParserSource(path=str(Path(context.evidence_root) / "stub.db"), description="stub source")]

    def validate(self, context: ParserContext, source: ParserSource) -> bool:
        return source.path.endswith("stub.db")

    def parse(self, context: ParserContext, source: ParserSource) -> ParsedMessagingData:
        conversation = Conversation(
            case_number=context.case_number,
            device_uid=context.device_uid,
            app_key=self.app_key,
            external_conversation_id="conv-001",
            conversation_name="Investigation Thread",
            conversation_type=CONVERSATION_GROUP,
            created_time="2026-07-07 10:00:00",
        )
        participants = [
            Participant(display_name="Alice", phone="+10000000001", profile_identifier="alice"),
            Participant(display_name="Bob", phone="+10000000002", profile_identifier="bob"),
        ]
        messages = [
            Message(
                external_message_id="msg-001",
                timestamp_utc="2026-07-07 10:01:00",
                sender_external_id="alice",
                receiver_external_id="bob",
                body="Meet at the office",
            ),
            Message(
                external_message_id="msg-002",
                timestamp_utc="2026-07-07 10:02:00",
                sender_external_id="bob",
                receiver_external_id="alice",
                body="Confirmed",
                reply_to_external_id="msg-001",
                attachments=[
                    Attachment(filename="photo.jpg", mime_type="image/jpeg", size=1024, hash="abc123hash")
                ],
            ),
        ]
        return ParsedMessagingData(
            conversations=[ParsedConversation(conversation=conversation, participants=participants, messages=messages)]
        )


class MessagingFrameworkTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp_dir.cleanup)
        self.tmp_dir = Path(self._tmp_dir.name)
        self.db_path = str(self.tmp_dir / "messaging.db")
        self.case_number = "CASE-MSG-1"
        self.device_uid = "DEV-MSG-1"
        self.evidence_root = self.tmp_dir / "evidence"
        self.evidence_root.mkdir(parents=True, exist_ok=True)

        self.engine = MessagingEngine(db_path=self.db_path)
        self.engine.register_parser(_StubMessagingParser())

        self.conversation_repository = ConversationRepository(db_path=self.db_path)
        self.participant_repository = ParticipantRepository(db_path=self.db_path)
        self.message_repository = MessageRepository(db_path=self.db_path)
        self.attachment_repository = AttachmentRepository(db_path=self.db_path)
        self.timeline_repository = TimelineRepository(db_path=self.db_path)
        self.search = MessagingSearch(db_path=self.db_path)

    def _context(self) -> ParserContext:
        return ParserContext(
            case_number=self.case_number,
            device_uid=self.device_uid,
            evidence_root=str(self.evidence_root),
        )

    def test_parser_registration_persists_app_metadata(self) -> None:
        apps = self.engine.list_apps()
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0]["app_key"], "stub_chat")
        self.assertEqual(apps[0]["display_name"], "Stub Chat")
        self.assertTrue(self.engine.registry.is_registered("stub_chat"))

    def test_conversation_creation_via_builder(self) -> None:
        builder = ConversationBuilder(db_path=self.db_path)
        conversation = Conversation(
            case_number=self.case_number,
            device_uid=self.device_uid,
            app_key="stub_chat",
            external_conversation_id="conv-direct",
            conversation_name="Direct Thread",
        )
        row = builder.upsert_conversation(conversation)
        self.assertEqual(row["conversation_name"], "Direct Thread")
        self.assertEqual(self.conversation_repository.count(case_number=self.case_number), 1)

    def test_participant_creation_and_deduplication(self) -> None:
        builder = ConversationBuilder(db_path=self.db_path)
        conversation = builder.upsert_conversation(
            Conversation(
                case_number=self.case_number,
                device_uid=self.device_uid,
                app_key="stub_chat",
                external_conversation_id="conv-participants",
            )
        )
        conversation_id = conversation["conversation_id"]
        first = builder.upsert_participant(
            conversation_id, Participant(display_name="Alice", profile_identifier="alice")
        )
        second = builder.upsert_participant(
            conversation_id, Participant(display_name="Alice Updated", profile_identifier="alice")
        )
        self.assertEqual(first["participant_id"], second["participant_id"])
        self.assertEqual(second["display_name"], "Alice Updated")
        self.assertEqual(len(self.participant_repository.list_by_conversation(conversation_id)), 1)

    def test_message_insertion_via_execute_parser(self) -> None:
        result = self.engine.execute_parser("stub_chat", self._context())
        self.assertEqual(result["sources_processed"], 1)
        self.assertEqual(result["new_messages"], 2)

        messages = self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
        self.assertEqual(len(messages), 2)
        by_external = {message["external_message_id"]: message for message in messages}
        reply_message = by_external["msg-002"]
        self.assertEqual(reply_message["reply_to_message_id"], by_external["msg-001"]["message_id"])

    def test_message_re_run_does_not_duplicate(self) -> None:
        context = self._context()
        first = self.engine.execute_parser("stub_chat", context)
        second = self.engine.execute_parser("stub_chat", context)
        self.assertEqual(first["new_messages"], 2)
        self.assertEqual(second["new_messages"], 0)
        self.assertEqual(self.message_repository.count(case_number=self.case_number), 2)

    def test_attachment_linking_to_evidence(self) -> None:
        evidence_manager = EvidenceManager(self.db_path)
        media_path = self.tmp_dir / "photo.jpg"
        media_path.write_bytes(b"fake-image-bytes")
        evidence_row = evidence_manager.register_file(
            self.case_number,
            self.device_uid,
            media_path,
            category="Images",
            collector_name="media",
        )

        builder = ConversationBuilder(db_path=self.db_path)
        conversation = builder.upsert_conversation(
            Conversation(
                case_number=self.case_number,
                device_uid=self.device_uid,
                app_key="stub_chat",
                external_conversation_id="conv-attach",
            )
        )
        participant = builder.upsert_participant(
            conversation["conversation_id"], Participant(profile_identifier="alice")
        )
        stored = builder.store(
            ParsedMessagingData(
                conversations=[
                    ParsedConversation(
                        conversation=Conversation(
                            case_number=self.case_number,
                            device_uid=self.device_uid,
                            app_key="stub_chat",
                            external_conversation_id="conv-attach",
                        ),
                        participants=[Participant(profile_identifier="alice")],
                        messages=[
                            Message(
                                external_message_id="msg-media",
                                timestamp_utc="2026-07-07 11:00:00",
                                sender_external_id="alice",
                                body="See attached",
                                attachments=[
                                    Attachment(
                                        filename="photo.jpg",
                                        mime_type="image/jpeg",
                                        evidence_id=evidence_row["id"],
                                    )
                                ],
                            )
                        ],
                    )
                ]
            )
        )
        message = stored.conversations[0].messages[0]
        self.assertIsNotNone(message.get("attachment_id"))
        attachment = self.attachment_repository.find_by_id(message["attachment_id"])
        self.assertIsNotNone(attachment)
        self.assertEqual(attachment["evidence_id"], evidence_row["id"])

    def test_timeline_publishing_api(self) -> None:
        result = self.engine.execute_parser("stub_chat", self._context(), publish_timeline=True)
        self.assertEqual(result["timeline_events"], 2)

        events = self.timeline_repository.filter(
            case_number=self.case_number,
            device_uid=self.device_uid,
            event_type="message_sent",
        )
        self.assertEqual(len(events), 2)
        self.assertTrue(all(event["source"] == "messaging" for event in events))

        second = self.engine.execute_parser("stub_chat", self._context(), publish_timeline=True)
        self.assertEqual(second["timeline_events"], 0)
        self.assertEqual(len(events), 2)

    def test_messaging_search_queries(self) -> None:
        self.engine.execute_parser("stub_chat", self._context(), publish_timeline=False)

        conversations = self.search.search_conversations(self.case_number, query="Investigation")
        self.assertEqual(len(conversations), 1)

        participants = self.search.search_participants(self.case_number, "Alice")
        self.assertEqual(len(participants), 1)

        messages = self.search.search_messages(self.case_number, query="office")
        self.assertEqual(len(messages), 1)

        by_app = self.search.search_messages(self.case_number, app_key="stub_chat")
        self.assertEqual(len(by_app), 2)

        dated = self.search.search_messages(
            self.case_number,
            date_from="2026-07-07 10:01:00",
            date_to="2026-07-07 10:01:59",
        )
        self.assertEqual(len(dated), 1)

    def test_repository_list_facades(self) -> None:
        self.engine.execute_parser("stub_chat", self._context(), publish_timeline=False)
        conversations = self.engine.list_conversations(self.case_number, self.device_uid)
        self.assertEqual(len(conversations), 1)
        participants = self.engine.list_participants(conversations[0]["conversation_id"])
        self.assertEqual(len(participants), 2)
        messages = self.engine.list_messages(conversations[0]["conversation_id"])
        self.assertEqual(len(messages), 2)


if __name__ == "__main__":
    unittest.main()
