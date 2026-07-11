"""Repository for the ``device_information`` table."""

from __future__ import annotations

from database.repositories._system_artifact_base import BaseSystemArtifactRepository


class DeviceRepository(BaseSystemArtifactRepository):
    table = "device_information"
    pk_column = "device_info_id"
    external_column = "external_device_info_id"
