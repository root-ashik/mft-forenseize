"""Acquisition plugin registry (Phase 7.7).

Future plugins (Restore Workspace, Export Import, Root Plugin, Forensic Agent,
Cloud Import) register here without changing parser or evidence architecture.
"""

from core.acquisition.plugins.registry import AcquisitionPluginRegistry, register_plugin

__all__ = ["AcquisitionPluginRegistry", "register_plugin"]
