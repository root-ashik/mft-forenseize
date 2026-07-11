"""Device acquisition pipeline.

Each module in this package owns collection of a single evidence artifact
type (device info, apps, contacts, media, documents, music, WhatsApp
media, file inventory). :class:`core.acquisition.engine.AcquisitionEngine`
wires them together; :class:`core.extraction_manager.ExtractionManager`
is the public controller applications use.
"""
