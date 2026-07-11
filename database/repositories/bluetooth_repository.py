"""Repository for the ``bluetooth_devices`` table."""

from __future__ import annotations

from database.repositories._system_artifact_base import BaseSystemArtifactRepository


class BluetoothRepository(BaseSystemArtifactRepository):
    table = "bluetooth_devices"
    pk_column = "bluetooth_id"
    external_column = "external_bluetooth_id"
