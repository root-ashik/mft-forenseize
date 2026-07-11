"""Data model for a single forensic timeline event.

``TimelineEvent`` is the common currency between every
:class:`core.timeline.sources.TimelineSource` implementation and
:class:`database.repositories.timeline_repository.TimelineRepository` --
sources build these (Qt-free, DB-free) and the builder is the only thing
that turns them into rows.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, Optional

#: Allowed severities -- kept small and fixed on purpose (see spec:
#: Info/Warning/Error) rather than an open string, so every consumer can
#: rely on exactly these three values.
SEVERITY_INFO = "Info"
SEVERITY_WARNING = "Warning"
SEVERITY_ERROR = "Error"
VALID_SEVERITIES = (SEVERITY_INFO, SEVERITY_WARNING, SEVERITY_ERROR)


@dataclass
class TimelineEvent:
    """One forensic event, ready to be persisted via ``TimelineRepository``.

    ``dedup_key`` must be a stable, source-computed natural key (e.g.
    ``"evidence:<id>:file_created"``) -- it is what lets the same source
    run be replayed (or two sources race) without ever creating duplicate
    rows, backed by the ``UNIQUE`` constraint on
    ``timeline_events.dedup_key``.
    """

    case_number: str
    device_uid: str
    event_timestamp_utc: str
    event_type: str
    title: str
    source: str
    dedup_key: str
    case_id: Optional[int] = None
    device_id: Optional[int] = None
    evidence_id: Optional[int] = None
    event_timestamp_local: Optional[str] = None
    collector_name: Optional[str] = None
    artifact_type: Optional[str] = None
    category: Optional[str] = None
    description: Optional[str] = None
    severity: str = SEVERITY_INFO
    source_file: Optional[str] = None
    evidence_reference: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = field(default=None)

    def __post_init__(self) -> None:
        if self.severity not in VALID_SEVERITIES:
            self.severity = SEVERITY_INFO

    def to_fields(self, created_at: Optional[str] = None) -> Dict[str, Any]:
        """Flatten to the column dict ``TimelineRepository.insert_event()``/``bulk_insert_events()`` expect."""
        return {
            "case_number": self.case_number,
            "device_uid": self.device_uid,
            "case_id": self.case_id,
            "device_id": self.device_id,
            "evidence_id": self.evidence_id,
            "event_timestamp_utc": self.event_timestamp_utc,
            "event_timestamp_local": self.event_timestamp_local,
            "source": self.source,
            "collector_name": self.collector_name,
            "artifact_type": self.artifact_type,
            "category": self.category,
            "event_type": self.event_type,
            "title": self.title,
            "description": self.description,
            "severity": self.severity,
            "source_file": self.source_file,
            "evidence_reference": self.evidence_reference,
            "metadata_json": json.dumps(self.metadata) if self.metadata is not None else None,
            "dedup_key": self.dedup_key,
            "created_at": created_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
