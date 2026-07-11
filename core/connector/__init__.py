"""MFT-Pro Forensic Connector lifecycle (Phase 8.1.2)."""

from core.connector.manager import ConnectorLifecycleManager
from core.connector.lifecycle import install_connector, is_connector_installed, uninstall_connector
from core.connector.verification import can_uninstall_connector

__all__ = [
    "ConnectorLifecycleManager",
    "can_uninstall_connector",
    "install_connector",
    "is_connector_installed",
    "uninstall_connector",
]
