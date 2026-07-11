"""Repository for the ``application_permissions`` table."""

from __future__ import annotations

from database.repositories._system_artifact_base import BaseSystemArtifactRepository


class PermissionRepository(BaseSystemArtifactRepository):
    table = "application_permissions"
    pk_column = "permission_id"
    external_column = "external_permission_id"
