"""Tests for artifact-centric Evidence Explorer categories."""

from __future__ import annotations

import unittest

from ui.evidence_viewer.artifact_categories import (
    apply_artifact_scope_to_query_kwargs,
    count_for_investigation_category,
    dashboard_stat_cards,
    scope_for_investigation_category,
    scope_for_source,
    sources_for_category,
)


class ArtifactCategoryTests(unittest.TestCase):
    def test_count_messages_includes_messaging_apps(self) -> None:
        counts = {
            "WhatsApp Images": 10,
            "WhatsApp Databases": 2,
            "Telegram Images": 5,
            "SMS": 3,
        }
        total = count_for_investigation_category(
            "messages",
            category_counts=counts,
            total_count=100,
            bookmarked_count=0,
        )
        self.assertEqual(total, 20)

    def test_scope_messages_uses_prefix_in(self) -> None:
        scope = scope_for_investigation_category("messages")
        kwargs = apply_artifact_scope_to_query_kwargs(scope, {})
        self.assertIn("category_prefix_in", kwargs)
        self.assertIn("WhatsApp", kwargs["category_prefix_in"])

    def test_scope_whatsapp_source(self) -> None:
        scope = scope_for_source("messages", "whatsapp")
        self.assertEqual(scope["category_prefix"], "WhatsApp")

    def test_sources_for_messages(self) -> None:
        counts = {"WhatsApp Images": 4, "Telegram Images": 2, "SMS": 1}
        sources = sources_for_category("messages", category_counts=counts)
        keys = {source.key for source in sources}
        self.assertIn("whatsapp", keys)
        self.assertIn("telegram", keys)
        self.assertIn("sms", keys)

    def test_dashboard_cards_include_bookmarks(self) -> None:
        cards = dashboard_stat_cards(
            category_counts={"Images": 5},
            total_count=5,
            bookmarked_count=2,
            deleted_count=1,
        )
        bookmark_card = next(card for card in cards if card["key"] == "bookmarks")
        self.assertEqual(bookmark_card["count"], 2)

    def test_deleted_scope_uses_or_flag(self) -> None:
        scope = scope_for_investigation_category("deleted")
        kwargs = apply_artifact_scope_to_query_kwargs(scope, {})
        self.assertTrue(kwargs.get("deleted_or_recovered"))

    def test_videos_deleted_source_combines_filters(self) -> None:
        scope = scope_for_source("videos", "deleted")
        kwargs = apply_artifact_scope_to_query_kwargs(scope, {})
        self.assertTrue(kwargs.get("deleted_flag"))
        self.assertIn("extension_in", kwargs)
        self.assertIn("category_prefix_in", kwargs)

    def test_deleted_videos_source_filters_by_extension(self) -> None:
        scope = scope_for_source("deleted", "videos")
        kwargs = apply_artifact_scope_to_query_kwargs(scope, {})
        self.assertTrue(kwargs.get("deleted_or_recovered"))
        self.assertIn("mp4", kwargs["extension_in"])

    def test_audio_downloads_source_filters_non_audio_files(self) -> None:
        scope = scope_for_source("audio", "downloads")
        kwargs = apply_artifact_scope_to_query_kwargs(scope, {})
        self.assertEqual(kwargs.get("category"), "Downloads")
        self.assertIn("extension_in", kwargs)
        self.assertIn("mp3", kwargs["extension_in"])
        self.assertNotIn("zip", kwargs["extension_in"])

    def test_audio_downloads_query_builder_applies_extension_filter(self) -> None:
        from ui.evidence_viewer.query_builder import build_evidence_query_kwargs

        scope = scope_for_source("audio", "downloads")
        kwargs = build_evidence_query_kwargs(scope=scope)
        self.assertEqual(kwargs.get("category"), "Downloads")
        self.assertIn("mp3", kwargs.get("extension_in", []))
        self.assertNotIn("zip", kwargs.get("extension_in", []))

    def test_deleted_sources_include_all_file_types(self) -> None:
        counts = {
            "_deleted_or_recovered_count": 12,
            "_deleted_images_count": 8,
            "_deleted_videos_count": 2,
            "_deleted_documents_count": 1,
            "_deleted_flag_count": 10,
            "_recovered_flag_count": 2,
        }
        sources = sources_for_category("deleted", category_counts=counts)
        keys = {source.key for source in sources}
        self.assertIn("all", keys)
        self.assertIn("videos", keys)
        self.assertIn("documents", keys)


if __name__ == "__main__":
    unittest.main()
