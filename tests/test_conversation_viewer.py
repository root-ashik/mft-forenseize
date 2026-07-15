"""Phase 5.3: Conversation Viewer tests."""

from __future__ import annotations

import csv
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from core.evidence.manager import EvidenceManager  # noqa: E402
from core.messaging.conversation_viewer_service import ConversationViewerService  # noqa: E402
from core.messaging.engine import MessagingEngine  # noqa: E402
from core.messaging.models import (  # noqa: E402
    CONVERSATION_GROUP,
    Attachment,
    Conversation,
    Message,
    Participant,
)
from core.messaging.parser_base import MessagingParser, ParsedConversation, ParsedMessagingData, ParserContext, ParserSource  # noqa: E402
from core.timeline.engine import TimelineEngine  # noqa: E402
from core.timeline.models import SEVERITY_INFO, TimelineEvent  # noqa: E402
from database.repositories.timeline_repository import TimelineRepository  # noqa: E402
from ui.conversation_viewer import (  # noqa: E402
    ConversationViewer,
    build_message_query_kwargs,
    build_message_timeline_dedup_key,
    compute_page_count,
    export_conversation_to_csv,
    export_conversation_to_json,
    format_forwarded_label,
    format_message_cell,
    format_reply_block,
    resolve_display_message_type,
)
from ui.evidence_viewer import EvidenceViewer  # noqa: E402
from ui.timeline_viewer import TimelineViewer  # noqa: E402

_APP = QApplication.instance() or QApplication([])


class ConversationViewerSeedTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = str(self.tmp_dir / "viewer.db")
        self.case_number = "CASE-CV-1"
        self.device_uid = "DEV-CV-1"

        self.engine = MessagingEngine(db_path=self.db_path)
        self.engine.register_parser(_SeedParser())
        context = ParserContext(
            case_number=self.case_number,
            device_uid=self.device_uid,
            evidence_root=str(self.tmp_dir / "evidence"),
        )
        self.engine.execute_parser("stub_chat", context, publish_timeline=False)

        media_path = self.tmp_dir / "photo.jpg"
        media_path.write_bytes(b"viewer-image")
        self.evidence_row = EvidenceManager(self.db_path).register_file(
            self.case_number,
            self.device_uid,
            media_path,
            category="Images",
            collector_name="media",
        )

        conversation = self.engine.list_conversations(self.case_number, self.device_uid)[0]
        builder = self.engine.conversation_builder
        builder.store(
            ParsedMessagingData(
                conversations=[
                    ParsedConversation(
                        conversation=Conversation(
                            case_number=self.case_number,
                            device_uid=self.device_uid,
                            app_key="stub_chat",
                            external_conversation_id="conv-attach",
                            conversation_name="Attachment Thread",
                        ),
                        participants=[Participant(profile_identifier="alice")],
                        messages=[
                            Message(
                                external_message_id="msg-media",
                                timestamp_utc="2026-07-07 12:00:00",
                                sender_external_id="alice",
                                body="See attached",
                                attachments=[
                                    Attachment(filename="photo.jpg", evidence_id=self.evidence_row["id"])
                                ],
                            )
                        ],
                    )
                ]
            )
        )
        self.conversation_id = conversation["conversation_id"]
        self.service = ConversationViewerService(self.db_path)

        timeline_repo = TimelineRepository(self.db_path)
        message = self.engine.list_messages(self.conversation_id)[0]
        timeline_repo.insert_event(
            TimelineEvent(
                case_number=self.case_number,
                device_uid=self.device_uid,
                event_timestamp_utc=message["timestamp_utc"],
                source="messaging",
                collector_name="stub_chat",
                artifact_type="message",
                category="Messaging",
                event_type="message_sent",
                title="Message in Investigation Thread",
                description=message.get("body"),
                severity=SEVERITY_INFO,
                metadata={"message_id": message["message_id"]},
                dedup_key=build_message_timeline_dedup_key(
                    "stub_chat",
                    self.conversation_id,
                    message["external_message_id"],
                ),
            ).to_fields()
        )

    def test_conversation_loading(self) -> None:
        summaries = self.service.list_conversation_summaries(self.case_number, self.device_uid)
        self.assertGreaterEqual(len(summaries), 1)
        self.assertTrue(any(row.get("last_activity") for row in summaries))

    def test_message_loading_and_pagination(self) -> None:
        total = self.service.count_messages(self.conversation_id)
        self.assertGreaterEqual(total, 2)
        page = self.service.list_messages(self.conversation_id, limit=1, offset=0, order_by="timestamp_utc ASC")
        self.assertEqual(len(page), 1)
        self.assertEqual(compute_page_count(total, 1), total)

    def test_attachment_linking(self) -> None:
        conversations = self.service.list_conversation_summaries(self.case_number, self.device_uid, query="Attachment")
        self.assertEqual(len(conversations), 1)
        conversation_id = conversations[0]["conversation_id"]
        attachments = self.service.list_attachments_for_conversation(conversation_id)
        self.assertEqual(len(attachments), 1)
        self.assertEqual(attachments[0]["evidence_id"], self.evidence_row["id"])

    def test_reply_and_forwarded_rendering_helpers(self) -> None:
        messages = self.service.list_messages(self.conversation_id, order_by="timestamp_utc ASC")
        by_external = {row["external_message_id"]: row for row in messages}
        reply = by_external["msg-002"]
        original = by_external["msg-001"]
        block = format_reply_block("Alice", original["body"], "Bob", reply["body"])
        self.assertIn("↓", block)
        self.assertIn("Bob replied", block)
        cell = format_message_cell(reply, "Bob", original, "Alice")
        self.assertIn("Confirmed", cell)
        self.assertIn("Forwarded", format_forwarded_label({"forwarded_flag": 1}))

    def test_search_and_filter_kwargs(self) -> None:
        kwargs = build_message_query_kwargs(
            search_text="Confirmed",
            message_type_filter="Text",
            date_filter="All Dates",
            forwarded_only=True,
            has_reply=True,
        )
        self.assertEqual(kwargs["query"], "Confirmed")
        self.assertEqual(kwargs["message_type"], "text")
        self.assertTrue(kwargs["forwarded_flag"])
        self.assertTrue(kwargs["has_reply"])

        filtered = self.service.list_messages(self.conversation_id, **kwargs)
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["external_message_id"], "msg-002")

    def test_timeline_navigation_dedup_key(self) -> None:
        message = self.service.list_messages(self.conversation_id, order_by="timestamp_utc ASC")[0]
        dedup_key = build_message_timeline_dedup_key(
            "stub_chat",
            self.conversation_id,
            message["external_message_id"],
        )
        event = self.service.find_timeline_event(dedup_key)
        self.assertIsNotNone(event)
        self.assertEqual(event["event_type"], "message_sent")

    def test_export_json_and_csv(self) -> None:
        payload = self.service.build_conversation_export_payload(self.conversation_id)
        json_path = self.tmp_dir / "export.json"
        csv_path = self.tmp_dir / "export.csv"
        self.assertGreater(export_conversation_to_json(payload, json_path), 0)
        self.assertGreater(export_conversation_to_csv(payload, csv_path), 0)
        loaded = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertIn("messages", loaded)
        with open(csv_path, encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        self.assertGreaterEqual(len(rows), 2)


class ConversationViewerWidgetTests(unittest.TestCase):
    def _wait_for_conversations(self, viewer: ConversationViewer, timeout_ms: int = 5000) -> None:
        from PySide6.QtWidgets import QApplication

        thread = viewer._conversation_load_thread
        if thread is not None and thread.isRunning():
            thread.wait(timeout_ms)
        app = QApplication.instance()
        if app is not None:
            app.processEvents()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = str(self.tmp_dir / "viewer-ui.db")
        self.case_number = "CASE-CV-UI"
        self.device_uid = "DEV-CV-UI"

        engine = MessagingEngine(db_path=self.db_path)
        engine.register_parser(_SeedParser())
        context = ParserContext(
            case_number=self.case_number,
            device_uid=self.device_uid,
            evidence_root=str(self.tmp_dir / "evidence"),
        )
        engine.execute_parser("stub_chat", context, publish_timeline=False)
        self.conversation_id = engine.list_conversations(self.case_number, self.device_uid)[0]["conversation_id"]

        media_path = self.tmp_dir / "photo.jpg"
        media_path.write_bytes(b"viewer-image")
        evidence_row = EvidenceManager(self.db_path).register_file(
            self.case_number,
            self.device_uid,
            media_path,
            category="Images",
            collector_name="media",
        )
        engine.conversation_builder.store(
            ParsedMessagingData(
                conversations=[
                    ParsedConversation(
                        conversation=Conversation(
                            case_number=self.case_number,
                            device_uid=self.device_uid,
                            app_key="stub_chat",
                            external_conversation_id="conv-attach",
                            conversation_name="Attachment Thread",
                        ),
                        participants=[Participant(profile_identifier="alice")],
                        messages=[
                            Message(
                                external_message_id="msg-media",
                                timestamp_utc="2026-07-07 12:00:00",
                                sender_external_id="alice",
                                body="See attached",
                                attachments=[Attachment(filename="photo.jpg", evidence_id=evidence_row["id"])],
                            )
                        ],
                    )
                ]
            )
        )
        conversations = engine.list_conversations(self.case_number, self.device_uid)
        self.attachment_conversation_id = next(
            row["conversation_id"]
            for row in conversations
            if row.get("conversation_name") == "Attachment Thread"
        )

    def test_viewer_loads_conversations(self) -> None:
        viewer = ConversationViewer(
            case_number=self.case_number,
            device_uid=self.device_uid,
            db_path=self.db_path,
            focus_conversation_id=self.conversation_id,
        )
        self._wait_for_conversations(viewer)
        self.assertGreater(viewer.conversation_tree.topLevelItemCount(), 0)
        self.assertIsNotNone(viewer._selected_conversation)
        self.assertGreater(viewer.chat_messages_layout.count(), 1)

    def test_evidence_navigation_opens_existing_viewer(self) -> None:
        service = ConversationViewerService(self.db_path)
        viewer = ConversationViewer(
            case_number=self.case_number,
            device_uid=self.device_uid,
            db_path=self.db_path,
        )
        viewer._selected_conversation = service.get_conversation(self.attachment_conversation_id)
        viewer._selected_message = service.list_messages(self.attachment_conversation_id)[0]
        with patch("ui.conversation_viewer.EvidenceViewer", autospec=True) as viewer_cls:
            viewer._open_selected_evidence()
        viewer_cls.assert_called_once()
        expected_evidence_id = service.list_attachments_for_message(viewer._selected_message["message_id"])[0]["evidence_id"]
        self.assertEqual(viewer_cls.call_args.kwargs.get("focus_evidence_id"), expected_evidence_id)

    def test_timeline_navigation_opens_existing_viewer(self) -> None:
        message = ConversationViewerService(self.db_path).list_messages(self.conversation_id)[0]
        viewer = ConversationViewer(
            case_number=self.case_number,
            device_uid=self.device_uid,
            db_path=self.db_path,
            focus_conversation_id=self.conversation_id,
        )
        self._wait_for_conversations(viewer)
        viewer._selected_conversation = ConversationViewerService(self.db_path).get_conversation(self.conversation_id)
        viewer._on_chat_bubble_selected(message)
        with patch("ui.conversation_viewer.TimelineViewer", autospec=True) as viewer_cls:
            viewer._open_selected_timeline_event()
        viewer_cls.assert_called_once()


class _SeedParser(MessagingParser):
    app_key = "stub_chat"
    display_name = "Stub Chat"
    package_names = ("com.example.stub",)

    def discover(self, context: ParserContext):
        return [ParserSource(path="stub.db", description="seed")]

    def validate(self, context, source):
        return True

    def parse(self, context, source):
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
            Participant(display_name="Alice", profile_identifier="alice"),
            Participant(display_name="Bob", profile_identifier="bob"),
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
                forwarded=True,
            ),
        ]
        return ParsedMessagingData(
            conversations=[ParsedConversation(conversation=conversation, participants=participants, messages=messages)]
        )


if __name__ == "__main__":
    unittest.main()
