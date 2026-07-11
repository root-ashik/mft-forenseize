"""Repository for ``recent_documents`` and ``media_metadata`` tables."""

from __future__ import annotations

from database.repositories._system_artifact_base import BaseSystemArtifactRepository


class DocumentRepository(BaseSystemArtifactRepository):
    table = "recent_documents"
    pk_column = "document_id"
    external_column = "external_document_id"


class MediaRepository(BaseSystemArtifactRepository):
    table = "media_metadata"
    pk_column = "media_id"
    external_column = "external_media_id"
