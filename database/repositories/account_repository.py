"""Repository for the ``accounts`` table."""

from __future__ import annotations

from database.repositories._system_artifact_base import BaseSystemArtifactRepository


class AccountRepository(BaseSystemArtifactRepository):
    table = "accounts"
    pk_column = "account_id"
    external_column = "external_account_id"
