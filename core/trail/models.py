"""Forensic trail dataclasses (Phase 7.5)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

TRAIL_TYPES = (
    "communication",
    "browser",
    "file",
    "application",
    "network",
    "media",
    "device",
    "download",
    "installation",
)


@dataclass
class TrailStep:
    step_type: str
    step_time: Optional[str]
    title: str
    description: Optional[str] = None
    source_domain: Optional[str] = None
    evidence_id: Optional[int] = None
    timeline_id: Optional[int] = None
    artifact_ref: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self) -> Dict[str, Any]:
        import json

        payload = {
            "step_type": self.step_type,
            "step_time": self.step_time,
            "title": self.title,
            "description": self.description,
            "source_domain": self.source_domain,
            "evidence_id": self.evidence_id,
            "timeline_id": self.timeline_id,
            "artifact_ref": self.artifact_ref,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
        }
        return payload


@dataclass
class TrailArtifactLink:
    artifact_domain: str
    artifact_type: str
    correlation_type: str
    evidence_id: Optional[int] = None
    timeline_id: Optional[int] = None
    artifact_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_fields(self) -> Dict[str, Any]:
        import json

        return {
            "artifact_domain": self.artifact_domain,
            "artifact_type": self.artifact_type,
            "correlation_type": self.correlation_type,
            "evidence_id": self.evidence_id,
            "timeline_id": self.timeline_id,
            "artifact_id": self.artifact_id,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
        }


@dataclass
class ForensicTrail:
    """Investigator-facing reconstructed activity trail."""

    trail_type: str
    external_trail_id: str
    start_time: Optional[str]
    end_time: Optional[str]
    primary_application: Optional[str]
    related_applications: List[str]
    confidence_score: float
    evidence_count: int
    steps: List[TrailStep] = field(default_factory=list)
    artifact_links: List[TrailArtifactLink] = field(default_factory=list)
    evidence_ids: List[int] = field(default_factory=list)
    timeline_ids: List[int] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    trail_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "trail_id": self.trail_id,
            "trail_type": self.trail_type,
            "external_trail_id": self.external_trail_id,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "primary_application": self.primary_application,
            "related_applications": self.related_applications,
            "confidence_score": self.confidence_score,
            "evidence_count": self.evidence_count,
            "evidence_ids": self.evidence_ids,
            "timeline_ids": self.timeline_ids,
            "supporting_artifacts": [link.to_fields() for link in self.artifact_links],
            "steps": [step.to_fields() for step in self.steps],
            "metadata": self.metadata,
        }

    def to_trail_fields(self, case_number: str, device_uid: str) -> Dict[str, Any]:
        import json

        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "trail_type": self.trail_type,
            "external_trail_id": self.external_trail_id,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "primary_application": self.primary_application,
            "related_applications": json.dumps(self.related_applications),
            "confidence_score": self.confidence_score,
            "evidence_count": self.evidence_count,
            "metadata_json": json.dumps(self.metadata) if self.metadata else None,
        }


@dataclass
class TrailSearchResult:
    trail_id: int
    trail_type: str
    start_time: Optional[str]
    end_time: Optional[str]
    primary_application: Optional[str]
    confidence_score: float
    evidence_count: int
    case_number: str
    device_uid: str
    primary_text: str
    secondary_text: Optional[str] = None
    raw: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload.pop("raw", None)
        return payload


@dataclass
class TrailSearchPage:
    results: List[TrailSearchResult]
    total: int
    limit: int
    offset: int
