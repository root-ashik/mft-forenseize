"""Repository for the ``storage_information`` table."""

from __future__ import annotations

from database.repositories._system_artifact_base import BaseSystemArtifactRepository


class StorageRepository(BaseSystemArtifactRepository):
    table = "storage_information"
    pk_column = "storage_id"
    external_column = "external_storage_id"
