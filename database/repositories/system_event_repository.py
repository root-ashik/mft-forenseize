"""Repository for the ``system_events`` staging table.

This is separate from the shared ``timeline_events`` table (owned by the
Timeline Engine and never redesigned here). ``system_events`` only records
the system-framework-native representation of an event so
:class:`~core.system.engine.SystemEngine` has something dedup-safe to read
from before/while publishing into the shared timeline, mirroring how
Browser/Messaging parsers hand ``ParsedTimelineEvent`` objects to their
engines.
"""

from __future__ import annotations

from database.repositories._system_artifact_base import BaseSystemArtifactRepository


class SystemEventRepository(BaseSystemArtifactRepository):
    table = "system_events"
    pk_column = "system_event_id"
    external_column = "external_event_id"
