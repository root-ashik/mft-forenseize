"""Repository for the ``sim_information`` table."""

from __future__ import annotations

from database.repositories._system_artifact_base import BaseSystemArtifactRepository


class SimRepository(BaseSystemArtifactRepository):
    table = "sim_information"
    pk_column = "sim_id"
    external_column = "external_sim_id"
