"""Repository for the ``downloads_metadata`` table."""

from __future__ import annotations

from database.repositories._system_artifact_base import BaseSystemArtifactRepository


class DownloadRepository(BaseSystemArtifactRepository):
    table = "downloads_metadata"
    pk_column = "download_id"
    external_column = "external_download_id"
