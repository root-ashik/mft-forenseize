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


if __name__ == "__main__":
    unittest.main()
