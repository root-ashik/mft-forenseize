"""WhatsApp acquisition package (Phase 5.1 discovery + Phase 5.2 engine)."""

from core.acquisition.whatsapp.acquisition_engine import WhatsAppAcquisitionEngine
from core.acquisition.whatsapp.discovery import WhatsAppDiscovery

__all__ = ["WhatsAppDiscovery", "WhatsAppAcquisitionEngine"]
