"""Phase 8.1 — WhatsApp Chat Acquisition Center.

Dedicated messaging acquisition pipeline that discovers, inventories,
acquires, and prepares every lawful WhatsApp chat source for parsing.
"""

from core.chat_acquisition.chat_capability import build_chat_capability
from core.chat_acquisition.chat_inventory import build_chat_inventory, write_chat_inventory
from core.chat_acquisition.chat_manager import ChatAcquisitionManager
from core.chat_acquisition.chat_manifest import build_chat_manifest, write_chat_manifest
from core.chat_acquisition.chat_pipeline import ChatAcquisitionPipeline
from core.chat_acquisition.chat_source_detector import discover_whatsapp_sources
from core.chat_acquisition.chat_workspace import ChatWorkspace

__all__ = [
    "ChatAcquisitionManager",
    "ChatAcquisitionPipeline",
    "ChatWorkspace",
    "build_chat_capability",
    "build_chat_inventory",
    "build_chat_manifest",
    "discover_whatsapp_sources",
    "write_chat_inventory",
    "write_chat_manifest",
]
