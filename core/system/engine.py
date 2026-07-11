"""Public facade for the System Artifact Framework.

Mirrors :class:`~core.browser.engine.BrowserEngine` /
:class:`~core.messaging.engine.MessagingEngine`: register parsers, execute
them, persist results through :class:`SystemArtifactBuilder`, and publish
timeline events into the shared ``timeline_events`` table.

Timeline events reach :meth:`publish_timeline_events` from two places: a
parser may emit some directly (purely from data it parsed, e.g. none in
Phase 7.3.2/7.3.3's parsers today), and :class:`SystemArtifactBuilder`
emits the rest itself once it knows -- from the database -- whether an
artifact is newly seen, changed, or gone (``*_detected`` vs. ``*_changed``/
``*_modified``/``*_removed``), which a database-free parser cannot know.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Type

from core.system.artifact_builder import StoredSystemResult, SystemArtifactBuilder
from core.system.parser_base import ParsedSystemData, ParserContext, ParserSource, SystemParser
from core.system.models import SystemTimelineEvent
from core.system.registry import SystemRegistry
from core.timeline.models import SEVERITY_INFO, TimelineEvent
from database.repositories.system_event_repository import SystemEventRepository
from database.repositories.system_source_repository import SystemRepository
from database.repositories.timeline_repository import TimelineRepository


class SystemEngine:
    """Register parsers, execute them, persist results, and publish timeline events."""

    def __init__(self, db_path: Optional[str] = None, registry: Optional[SystemRegistry] = None) -> None:
        self.db_path = db_path
        self.registry = registry or SystemRegistry()
        self.artifact_builder = SystemArtifactBuilder(db_path)
        self.source_repository = SystemRepository(db_path)
        self.event_repository = SystemEventRepository(db_path)
        self.timeline_repository = TimelineRepository(db_path)

        from core.system.search import SystemSearch
        from core.system.analytics import SystemAnalytics
        from core.system.correlation import SystemCorrelationEngine

        self.search = SystemSearch(db_path)
        self.analytics = SystemAnalytics(db_path)
        self.correlation = SystemCorrelationEngine(db_path)

    def register_parser(self, parser: SystemParser | Type[SystemParser]) -> SystemParser:
        return self.registry.register(parser)

    def list_registered_parsers(self) -> List[SystemParser]:
        return self.registry.list_registered()

    def discover(self, source_key: str, context: ParserContext) -> List[ParserSource]:
        return self._require_parser(source_key).discover(context)

    def validate(self, source_key: str, context: ParserContext, source: ParserSource) -> bool:
        return self._require_parser(source_key).validate(context, source)

    def parse(self, source_key: str, context: ParserContext, source: ParserSource) -> ParsedSystemData:
        parser = self._require_parser(source_key)
        if not parser.validate(context, source):
            raise ValueError(f"Parser source is not valid for source_key '{source_key}': {source.path}")
        return parser.parse(context, source)

    def execute_parser(
        self,
        source_key: str,
        context: ParserContext,
        source: Optional[ParserSource] = None,
        publish_timeline: bool = True,
    ) -> Dict[str, Any]:
        parser = self._require_parser(source_key)
        sources = [source] if source is not None else parser.discover(context)
        if not sources:
            return {"source_key": source_key, "sources_processed": 0, "new_artifacts": 0, "timeline_events": 0}

        total_new_artifacts = 0
        total_timeline_events = 0
        stored_results: List[StoredSystemResult] = []
        all_warnings: List[str] = []

        for candidate in sources:
            if not parser.validate(context, candidate):
                continue
            parsed_data = parser.parse(context, candidate)
            all_warnings.extend(parsed_data.warnings)
            stored = self.store_parsed_data(parsed_data)
            stored_results.append(stored)
            total_new_artifacts += stored.new_artifacts
            if publish_timeline:
                total_timeline_events += self.publish_timeline_events(stored, context, parsed_data)

        return {
            "source_key": source_key,
            "sources_processed": len(stored_results),
            "new_artifacts": total_new_artifacts,
            "timeline_events": total_timeline_events,
            "warnings": all_warnings,
            "stored": stored_results,
        }

    def store_parsed_data(self, parsed_data: ParsedSystemData) -> StoredSystemResult:
        return self.artifact_builder.store(parsed_data)

    def publish_timeline_events(
        self,
        stored: StoredSystemResult,
        context: ParserContext,
        parsed_data: Optional[ParsedSystemData] = None,
    ) -> int:
        """Record every :class:`SystemTimelineEvent` into ``system_events`` and the shared timeline.

        Events come from two places: ``stored.timeline_events`` (emitted by
        :class:`SystemArtifactBuilder` once it knows, from the database,
        whether an artifact is new/changed/removed) and
        ``parsed_data.timeline_events`` (emitted directly by the parser
        from data alone, e.g. none in the parsers shipped today -- kept for
        forward compatibility with parsers that don't need any DB-aware
        distinction).
        """
        supplements: List[SystemTimelineEvent] = list(stored.timeline_events)
        if parsed_data is not None:
            supplements.extend(parsed_data.timeline_events)
        if not supplements:
            return 0

        # ``dedup_key`` is the actual identity of "one real-world event";
        # two supplements sharing it (e.g. a builder-derived event and a
        # parser-emitted one describing the same occurrence) must collapse
        # to a single ``system_events`` row, not just a single
        # ``timeline_events`` row (which ``bulk_insert_events`` already
        # dedupes via its ``UNIQUE`` column).
        seen_dedup_keys: set = set()
        deduped_supplements: List[SystemTimelineEvent] = []
        for supplement in supplements:
            if supplement.dedup_key in seen_dedup_keys:
                continue
            seen_dedup_keys.add(supplement.dedup_key)
            deduped_supplements.append(supplement)
        supplements = deduped_supplements

        source_lookup: Dict[str, int] = {
            stored_source.source["source_key"]: stored_source.source["source_id"] for stored_source in stored.sources
        }
        fallback_source_id = next(iter(source_lookup.values()), None)

        events: List[TimelineEvent] = []
        for supplement in supplements:
            source_key = supplement.metadata.get("source_key", "system")
            source_id = source_lookup.get(source_key, fallback_source_id)
            if source_id is not None:
                self.event_repository.upsert(
                    supplement.to_fields(
                        case_number=context.case_number,
                        device_uid=context.device_uid,
                        source_key=source_key,
                        source_id=source_id,
                    )
                )
            events.append(self._timeline_event_from_parsed(supplement, context))

        if not events:
            return 0
        return self.timeline_repository.bulk_insert_events([event.to_fields() for event in events])

    @staticmethod
    def _timeline_event_from_parsed(supplement: SystemTimelineEvent, context: ParserContext) -> TimelineEvent:
        return TimelineEvent(
            case_number=context.case_number,
            device_uid=context.device_uid,
            case_id=context.case_id,
            device_id=context.device_id,
            evidence_id=supplement.evidence_id,
            event_timestamp_utc=supplement.event_timestamp_utc,
            source="system",
            collector_name=supplement.metadata.get("source_key", "system"),
            artifact_type=supplement.artifact_type,
            category=supplement.category,
            event_type=supplement.event_type,
            title=supplement.title,
            description=supplement.description,
            severity=SEVERITY_INFO,
            metadata=dict(supplement.metadata),
            dedup_key=supplement.dedup_key,
        )

    def list_sources(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        source_key: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        return self.source_repository.filter(case_number=case_number, device_uid=device_uid, source_key=source_key)

    def _require_parser(self, source_key: str) -> SystemParser:
        parser = self.registry.get(source_key)
        if parser is None:
            raise KeyError(f"No SystemParser registered for source_key '{source_key}'")
        return parser
