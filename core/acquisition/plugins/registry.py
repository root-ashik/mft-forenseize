"""Pluggable acquisition extension registry (Phase 7.7)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional


@dataclass
class AcquisitionPlugin:
    """Metadata for an optional acquisition extension."""

    key: str
    display_name: str
    description: str
    enabled: bool = False
    run: Optional[Callable[..., Dict[str, Any]]] = None


class AcquisitionPluginRegistry:
    """Register and list acquisition plugins without coupling to the core engine."""

    _plugins: Dict[str, AcquisitionPlugin] = {}

    @classmethod
    def register(cls, plugin: AcquisitionPlugin) -> None:
        cls._plugins[plugin.key] = plugin

    @classmethod
    def list_plugins(cls) -> List[AcquisitionPlugin]:
        return list(cls._plugins.values())

    @classmethod
    def get(cls, key: str) -> Optional[AcquisitionPlugin]:
        return cls._plugins.get(key)


def register_plugin(
    key: str,
    display_name: str,
    description: str,
    *,
    enabled: bool = False,
    run: Optional[Callable[..., Dict[str, Any]]] = None,
) -> None:
    AcquisitionPluginRegistry.register(
        AcquisitionPlugin(
            key=key,
            display_name=display_name,
            description=description,
            enabled=enabled,
            run=run,
        )
    )


# Reserved slots for future Phase 8+ plugins — disabled by default.
register_plugin("restore_workspace", "Restore Workspace", "Import from device backup workspace", enabled=False)
register_plugin("export_import", "Export Import", "Import third-party export packages", enabled=False)
register_plugin("root_plugin", "Root Plugin", "Elevated /data access via root", enabled=False)
register_plugin("forensic_agent", "Forensic Agent", "On-device agent-assisted acquisition", enabled=False)
register_plugin("cloud_import", "Cloud Import", "Cloud backup import", enabled=False)
