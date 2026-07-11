"""Validation domain models (Phase 7.8)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional


@dataclass
class CoverageScore:
    domain: str
    discovered: int
    acquired: int
    percentage: float

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class MissingArtifact:
    application: str
    artifact_name: str
    status: str
    reason: str
    acquisition_method_attempted: str
    recommended_next_step: str

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ChatRecoverability:
    app_key: str
    display_name: str
    database_available: bool
    backup_available: bool
    media_available: bool
    parser_ready: bool
    reason: str
    recoverability: str
    recommended_workflow: str

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ParserReadiness:
    parser_key: str
    display_name: str
    status: str
    missing_dependencies: List[str] = field(default_factory=list)
    evidence_count: int = 0
    parsed_count: int = 0

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ValidationReport:
    case_number: str
    device_uid: str
    generated_at: str
    coverage_scores: List[CoverageScore]
    overall_coverage_percent: float
    missing_artifacts: List[MissingArtifact]
    chat_recoverability: List[ChatRecoverability]
    parser_readiness: List[ParserReadiness]
    acquisition_quality: Dict[str, Any]
    timeline_completeness: Dict[str, Any]
    evidence_counts: Dict[str, Any]
    metadata: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "case_number": self.case_number,
            "device_uid": self.device_uid,
            "generated_at": self.generated_at,
            "coverage_scores": [item.as_dict() for item in self.coverage_scores],
            "overall_coverage_percent": self.overall_coverage_percent,
            "missing_artifacts": [item.as_dict() for item in self.missing_artifacts],
            "chat_recoverability": [item.as_dict() for item in self.chat_recoverability],
            "parser_readiness": [item.as_dict() for item in self.parser_readiness],
            "acquisition_quality": self.acquisition_quality,
            "timeline_completeness": self.timeline_completeness,
            "evidence_counts": self.evidence_counts,
            "metadata": self.metadata,
        }

    @classmethod
    def empty(cls, case_number: str, device_uid: str) -> "ValidationReport":
        return cls(
            case_number=case_number,
            device_uid=device_uid,
            generated_at=datetime.now().isoformat(),
            coverage_scores=[],
            overall_coverage_percent=0.0,
            missing_artifacts=[],
            chat_recoverability=[],
            parser_readiness=[],
            acquisition_quality={},
            timeline_completeness={},
            evidence_counts={},
        )
