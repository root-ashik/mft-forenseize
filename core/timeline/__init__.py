"""Forensic Timeline Engine (Phase 4.1).

Builds a normalized, chronological event log from already-acquired
evidence -- the backbone future modules (Timeline Viewer, Reports,
Messaging, Browser Analysis, Recovery, AI analysis) are expected to read
from instead of re-deriving events from raw evidence/acquisition data
themselves.

Layout:

- :mod:`core.timeline.models` -- the :class:`TimelineEvent` data model.
- :mod:`core.timeline.sources` -- pluggable, incremental event generators
  (:class:`TimelineSource` and the concrete evidence/acquisition/device
  sources).
- :mod:`core.timeline.builder` -- :class:`TimelineBuilder`, which runs the
  registered sources and persists their output.
- :mod:`core.timeline.engine` -- :class:`TimelineEngine`, the public
  facade (build/search/bookmark) other modules should depend on.

Raw SQL against ``timeline_events``/``timeline_sources``/
``timeline_bookmarks`` lives exclusively in
``database.repositories.timeline_repository``,
``timeline_source_repository``, and ``timeline_bookmark_repository`` --
nothing in this package holds a ``sqlite3`` connection directly, and
nothing here imports Qt/UI code.
"""

from core.timeline.builder import TimelineBuilder
from core.timeline.engine import TimelineEngine
from core.timeline.models import TimelineEvent
from core.timeline.sources import (
    AcquisitionLifecycleEventsSource,
    DeviceLifecycleEventsSource,
    EvidenceFileEventsSource,
    TimelineBuildContext,
    TimelineSource,
)

__all__ = [
    "AcquisitionLifecycleEventsSource",
    "DeviceLifecycleEventsSource",
    "EvidenceFileEventsSource",
    "TimelineBuildContext",
    "TimelineBuilder",
    "TimelineEngine",
    "TimelineEvent",
    "TimelineSource",
]
