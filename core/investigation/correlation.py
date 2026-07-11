"""Cross-framework correlation facade (Phase 7.4).

``CorrelationEngine`` combines the correlation buckets that already exist
per framework (:class:`~core.system.correlation.SystemCorrelationEngine`,
:class:`~core.browser.correlation.BrowserCorrelationEngine`) into one
``summary()``, and adds the one cross-domain signal neither of those
already covers: matching a System Framework account's actual identifier
(phone number/username/email in ``accounts.account_name``) against
Messaging Framework participants, not just the account's provider
namespace (which ``SystemCorrelationEngine.accounts_to_messaging_applications``
already does). No new SQL -- everything here reads through existing
repository methods (``AccountRepository.filter``,
``ParticipantRepository.search``, ``ConversationRepository.find_by_id``).
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from core.browser.correlation import BrowserCorrelationEngine
from core.system.correlation import SystemCorrelationEngine
from database.repositories.account_repository import AccountRepository
from database.repositories.conversation_repository import ConversationRepository
from database.repositories.participant_repository import ParticipantRepository

#: Only account providers that are also genuine Messaging Framework apps
#: (see ``core.system.parsers.readers.classify_account_provider``) are
#: worth an identity match -- matching e.g. a "Google" account's email
#: against messaging participants (phone/username) is not a meaningful
#: signal and would just add noise.
_MESSAGING_PROVIDERS = {"WhatsApp", "Telegram", "Signal", "Instagram", "Messenger"}

#: Skip implausibly short account identifiers (e.g. a single digit) --
#: they would match far too many participants to be a useful signal.
_MIN_IDENTIFIER_LENGTH = 4


def _account_provider(row: Dict[str, Any]) -> Optional[str]:
    raw = row.get("metadata_json")
    if not raw:
        return None
    try:
        metadata = json.loads(raw) or {}
    except (TypeError, ValueError):
        return None
    return metadata.get("provider")


class CorrelationEngine:
    """Correlate artifacts across the System, Browser, and Messaging frameworks."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self._system = SystemCorrelationEngine(db_path)
        self._browser = BrowserCorrelationEngine(db_path)
        self._accounts = AccountRepository(db_path)
        self._participants = ParticipantRepository(db_path)
        self._conversations = ConversationRepository(db_path)

    def summary(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "system": self._system.summary(case_number, device_uid),
            "browser": self._browser.summary(case_number, device_uid),
            "messaging_contacts_to_accounts": self.messaging_contacts_to_accounts(case_number, device_uid),
        }

    def messaging_contacts_to_accounts(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        """Match a system account's real identifier (not just its provider) to a messaging participant.

        Complements :meth:`~core.system.correlation.SystemCorrelationEngine.accounts_to_messaging_applications`,
        which only confirms an account's *provider* has a matching
        conversation app -- this confirms the account's actual
        name/phone/email string appears as a participant identifier in
        that same provider's conversations.
        """
        matches: List[Dict[str, Any]] = []
        accounts = self._accounts.filter(case_number=case_number, device_uid=device_uid)
        for account in accounts:
            provider = _account_provider(account)
            if provider not in _MESSAGING_PROVIDERS:
                continue
            identifier = (account.get("account_name") or "").strip()
            if len(identifier) < _MIN_IDENTIFIER_LENGTH:
                continue
            for participant in self._participants.search(case_number, identifier, device_uid=device_uid):
                conversation = self._conversations.find_by_id(participant.get("conversation_id"))
                if not conversation:
                    continue
                matches.append(
                    {
                        "account_id": account.get("account_id"),
                        "account_name": account.get("account_name"),
                        "account_type": account.get("account_type"),
                        "provider": provider,
                        "participant_id": participant.get("participant_id"),
                        "participant_display_name": participant.get("display_name"),
                        "conversation_id": conversation.get("conversation_id"),
                        "app_key": conversation.get("app_key"),
                        "conversation_name": conversation.get("conversation_name"),
                    }
                )
        return matches
