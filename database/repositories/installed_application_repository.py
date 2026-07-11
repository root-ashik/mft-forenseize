"""Repository for the ``installed_applications`` table."""

from __future__ import annotations

from database.repositories._system_artifact_base import BaseSystemArtifactRepository


class InstalledApplicationRepository(BaseSystemArtifactRepository):
    table = "installed_applications"
    pk_column = "application_id"
    external_column = "external_application_id"
