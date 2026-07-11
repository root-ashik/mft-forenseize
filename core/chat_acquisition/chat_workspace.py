"""Chat workspace and future acquisition plugin interfaces."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class ChatPluginResult:
    """Result from a future chat acquisition plugin."""

    plugin_key: str
    status: str
    artifacts: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    error: Optional[str] = None


class ChatAcquisitionPlugin(ABC):
    """Base interface for future Phase 8 chat recovery plugins."""

    key: str = "generic"
    display_name: str = "Generic Chat Plugin"
    enabled: bool = False

    @abstractmethod
    def can_handle(self, inventory: Dict[str, Any]) -> bool:
        """Return whether this plugin applies to the current inventory."""

    @abstractmethod
    def run(self, workspace: "ChatWorkspace", context: Dict[str, Any]) -> ChatPluginResult:
        """Execute plugin acquisition (not implemented in Phase 8.1)."""


class RestoreWorkspacePlugin(ChatAcquisitionPlugin):
    key = "restore_workspace"
    display_name = "Restore Workspace"
    enabled = False

    def can_handle(self, inventory: Dict[str, Any]) -> bool:
        return (inventory.get("categories") or {}).get("Backups", {}).get("status") == "Found"

    def run(self, workspace: "ChatWorkspace", context: Dict[str, Any]) -> ChatPluginResult:
        return ChatPluginResult(
            plugin_key=self.key,
            status="not_implemented",
            warnings=["Restore Workspace plugin reserved for future Phase 8"],
        )


class AuthorizedImportPlugin(ChatAcquisitionPlugin):
    key = "export_import"
    display_name = "Authorized Import"
    enabled = False

    def can_handle(self, inventory: Dict[str, Any]) -> bool:
        return False

    def run(self, workspace: "ChatWorkspace", context: Dict[str, Any]) -> ChatPluginResult:
        return ChatPluginResult(plugin_key=self.key, status="not_implemented")


class BackupImportPlugin(ChatAcquisitionPlugin):
    key = "backup_import"
    display_name = "Backup Import"
    enabled = False

    def can_handle(self, inventory: Dict[str, Any]) -> bool:
        return (inventory.get("categories") or {}).get("Backups", {}).get("status") == "Found"

    def run(self, workspace: "ChatWorkspace", context: Dict[str, Any]) -> ChatPluginResult:
        return ChatPluginResult(plugin_key=self.key, status="not_implemented")


class CloudImportPlugin(ChatAcquisitionPlugin):
    key = "cloud_import"
    display_name = "Cloud Import"
    enabled = False

    def can_handle(self, inventory: Dict[str, Any]) -> bool:
        return False

    def run(self, workspace: "ChatWorkspace", context: Dict[str, Any]) -> ChatPluginResult:
        return ChatPluginResult(plugin_key=self.key, status="not_implemented")


class BusinessWhatsAppPlugin(ChatAcquisitionPlugin):
    key = "whatsapp_business"
    display_name = "WhatsApp Business"
    enabled = False

    def can_handle(self, inventory: Dict[str, Any]) -> bool:
        packages = inventory.get("packages") or {}
        return bool(packages.get("whatsapp_business", {}).get("installed"))

    def run(self, workspace: "ChatWorkspace", context: Dict[str, Any]) -> ChatPluginResult:
        return ChatPluginResult(plugin_key=self.key, status="not_implemented", warnings=["Business package detection only"])


FUTURE_PLUGINS: List[ChatAcquisitionPlugin] = [
    RestoreWorkspacePlugin(),
    AuthorizedImportPlugin(),
    BackupImportPlugin(),
    CloudImportPlugin(),
    BusinessWhatsAppPlugin(),
]


class ChatWorkspace:
    """On-disk workspace for chat acquisition artifacts and future imports."""

    def __init__(self, device_root: Path) -> None:
        self.device_root = device_root
        self.root = device_root / "chat_workspace"
        self.imports = self.root / "imports"
        self.staging = self.root / "staging"
        self.reports = self.root / "reports"
        self.ensure_layout()

    def ensure_layout(self) -> None:
        for folder in (self.root, self.imports, self.staging, self.reports):
            folder.mkdir(parents=True, exist_ok=True)

    def list_future_plugins(self) -> List[Dict[str, Any]]:
        return [
            {"key": plugin.key, "display_name": plugin.display_name, "enabled": plugin.enabled}
            for plugin in FUTURE_PLUGINS
        ]

    def suggest_plugins(self, inventory: Dict[str, Any]) -> List[str]:
        return [plugin.key for plugin in FUTURE_PLUGINS if plugin.can_handle(inventory)]
