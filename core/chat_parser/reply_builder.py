"""Resolve quoted / reply message references."""

from __future__ import annotations

from typing import Optional

from core.messaging.parsers.whatsapp_db_reader import WhatsAppDatabaseReader


class ReplyBuilder:
    def external_reply_id(
        self,
        reader: WhatsAppDatabaseReader,
        quote_row_id: Optional[int],
    ) -> Optional[str]:
        if quote_row_id is None:
            return None
        return reader.quote_external_id(quote_row_id)

    def is_reply(self, quote_row_id: Optional[int]) -> bool:
        return quote_row_id is not None
