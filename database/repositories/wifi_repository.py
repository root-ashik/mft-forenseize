"""Repository for the ``wifi_networks`` table."""

from __future__ import annotations

from database.repositories._system_artifact_base import BaseSystemArtifactRepository


class WifiRepository(BaseSystemArtifactRepository):
    table = "wifi_networks"
    pk_column = "wifi_id"
    external_column = "external_wifi_id"
