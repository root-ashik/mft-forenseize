"""Phase 7.4: CorrelationEngine tests.

Covers ``summary()`` delegating correctly to ``SystemCorrelationEngine``/
``BrowserCorrelationEngine``, and the new ``messaging_contacts_to_accounts``
identity-matching signal (matches on account name + provider, doesn't match
non-messaging providers or short/unrelated identifiers).
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.investigation.correlation import CorrelationEngine
from core.system.models import AccountInfo
from database.mft_database import MFTDatabase
from database.repositories.account_repository import AccountRepository
from database.repositories.conversation_repository import ConversationRepository
from database.repositories.participant_repository import ParticipantRepository
from database.repositories.system_source_repository import SystemRepository


class CorrelationEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "investigation_correlation.db")
        MFTDatabase(self.db_path)
        self.case_number = "CASE-INV-CORR"
        self.device_uid = "DEV-INV-CORR"
        self.correlation = CorrelationEngine(self.db_path)

        source_row = SystemRepository(self.db_path).insert(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "source_key": "android_system",
                "external_source_id": f"android-system-{self.device_uid}",
                "source_name": "Android Device System Artifacts",
                "created_at": "2024-01-01 00:00:00",
            }
        )
        self.scope = dict(
            case_number=self.case_number,
            device_uid=self.device_uid,
            source_key="android_system",
            source_id=source_row["source_id"],
        )

    def _insert_account(self, account_name: str, provider: str, account_type: str = "com.whatsapp") -> None:
        account = AccountInfo(
            external_account_id=f"acct-{account_name}",
            account_type=account_type,
            account_name=account_name,
            metadata={"provider": provider},
        ).to_fields(**self.scope)
        AccountRepository(self.db_path).upsert(account)

    def _insert_conversation_with_participant(self, app_key: str, identifier: str) -> int:
        conversation = ConversationRepository(self.db_path).insert(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "app_key": app_key,
                "external_conversation_id": f"conv-{identifier}",
                "conversation_name": "Chat",
            }
        )
        ParticipantRepository(self.db_path).insert(
            {
                "conversation_id": conversation["conversation_id"],
                "display_name": "Contact",
                "phone": identifier,
                "profile_identifier": identifier,
            }
        )
        return conversation["conversation_id"]

    def test_summary_contains_system_browser_and_messaging_contacts_sections(self) -> None:
        summary = self.correlation.summary(self.case_number, self.device_uid)
        self.assertIn("system", summary)
        self.assertIn("browser", summary)
        self.assertIn("messaging_contacts_to_accounts", summary)

    def test_matches_account_identifier_against_messaging_participant(self) -> None:
        self._insert_account("+15551234567", provider="WhatsApp")
        self._insert_conversation_with_participant("whatsapp", "+15551234567")

        matches = self.correlation.messaging_contacts_to_accounts(self.case_number, self.device_uid)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["account_name"], "+15551234567")
        self.assertEqual(matches[0]["provider"], "WhatsApp")
        self.assertEqual(matches[0]["app_key"], "whatsapp")

    def test_does_not_match_non_messaging_provider_accounts(self) -> None:
        self._insert_account("alice@gmail.com", provider="Google", account_type="com.google")
        self._insert_conversation_with_participant("whatsapp", "alice@gmail.com")

        matches = self.correlation.messaging_contacts_to_accounts(self.case_number, self.device_uid)
        self.assertEqual(matches, [])

    def test_does_not_match_when_no_participant_shares_the_identifier(self) -> None:
        self._insert_account("+15559999999", provider="Signal", account_type="org.thoughtcrime.securesms")
        self._insert_conversation_with_participant("whatsapp", "+15551234567")

        matches = self.correlation.messaging_contacts_to_accounts(self.case_number, self.device_uid)
        self.assertEqual(matches, [])

    def test_skips_implausibly_short_identifiers(self) -> None:
        self._insert_account("99", provider="Telegram", account_type="org.telegram.messenger")
        self._insert_conversation_with_participant("telegram", "99")

        matches = self.correlation.messaging_contacts_to_accounts(self.case_number, self.device_uid)
        self.assertEqual(matches, [])

    def test_empty_case_returns_empty_correlation_results(self) -> None:
        summary = self.correlation.summary("NO-SUCH-CASE")
        self.assertEqual(summary["messaging_contacts_to_accounts"], [])


if __name__ == "__main__":
    unittest.main()
