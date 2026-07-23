"""Conversation threading for indexed mail."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from core.mail.mail_store import MailStore


def list_conversations(
    store: MailStore,
    *,
    folder: Optional[str] = None,
    import_key: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
) -> Tuple[List[Dict[str, Any]], int]:
    return store.list_conversations(
        folder=folder,
        import_key=import_key,
        limit=limit,
        offset=offset,
    )


def get_conversation_messages(store: MailStore, thread_key: str) -> List[Dict[str, Any]]:
    return store.get_thread_messages(thread_key)
