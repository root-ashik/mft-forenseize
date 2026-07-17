"""Public facade for the Browser Forensics Framework (Phase 7.1)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Type

from core.browser.app_registry import BrowserAppRegistry
from core.browser.artifact_builder import BrowserArtifactBuilder, StoredBrowserResult
from core.browser.parser_base import BrowserParser, ParsedBrowserData, ParsedTimelineEvent, ParserContext, ParserSource
from core.timeline.models import SEVERITY_INFO, TimelineEvent
from database.repositories.browser_app_repository import BrowserAppRepository
from database.repositories.browser_profile_repository import BrowserProfileRepository
from database.repositories.timeline_repository import TimelineRepository
from database.mft_database import resolve_db_path


class BrowserEngine:
    """Register parsers, execute them, persist results, and publish timeline events."""

    def __init__(self, db_path: Optional[str] = None, registry: Optional[BrowserAppRegistry] = None) -> None:
        db_path = resolve_db_path(db_path)
        self.db_path = db_path
        self.registry = registry or BrowserAppRegistry()
        self.browser_app_repository = BrowserAppRepository(db_path)
        self.artifact_builder = BrowserArtifactBuilder(db_path)
        from core.browser.search_engine import UnifiedBrowserSearchEngine

        self.unified_search = UnifiedBrowserSearchEngine(db_path)
        from core.browser.analytics import BrowserAnalytics
        from core.browser.correlation import BrowserCorrelationEngine

        self.analytics = BrowserAnalytics(db_path)
        self.correlation = BrowserCorrelationEngine(db_path)
        self.timeline_repository = TimelineRepository(db_path)
        self.profile_repository = BrowserProfileRepository(db_path)

    def register_parser(self, parser: BrowserParser | Type[BrowserParser]) -> BrowserParser:
        instance = self.registry.register(parser)
        package_name = instance.package_names[0] if getattr(instance, "package_names", None) else None
        self.browser_app_repository.register(instance.app_key, instance.display_name, package_name)
        return instance

    def list_registered_parsers(self) -> List[BrowserParser]:
        return self.registry.list_registered()

    def discover(self, app_key: str, context: ParserContext) -> List[ParserSource]:
        return self._require_parser(app_key).discover(context)

    def validate(self, app_key: str, context: ParserContext, source: ParserSource) -> bool:
        return self._require_parser(app_key).validate(context, source)

    def parse(self, app_key: str, context: ParserContext, source: ParserSource) -> ParsedBrowserData:
        parser = self._require_parser(app_key)
        if not parser.validate(context, source):
            raise ValueError(f"Parser source is not valid for app '{app_key}': {source.path}")
        return parser.parse(context, source)

    def execute_parser(
        self,
        app_key: str,
        context: ParserContext,
        source: Optional[ParserSource] = None,
        publish_timeline: bool = True,
    ) -> Dict[str, Any]:
        parser = self._require_parser(app_key)
        sources = [source] if source is not None else parser.discover(context)
        if not sources:
            return {"app_key": app_key, "sources_processed": 0, "new_artifacts": 0, "timeline_events": 0}

        total_new_artifacts = 0
        total_timeline_events = 0
        stored_results: List[StoredBrowserResult] = []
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
            "app_key": app_key,
            "sources_processed": len(stored_results),
            "new_artifacts": total_new_artifacts,
            "timeline_events": total_timeline_events,
            "warnings": all_warnings,
            "stored": stored_results,
        }

    def store_parsed_data(self, parsed_data: ParsedBrowserData) -> StoredBrowserResult:
        return self.artifact_builder.store(parsed_data)

    def publish_timeline_events(
        self,
        stored: StoredBrowserResult,
        context: ParserContext,
        parsed_data: Optional[ParsedBrowserData] = None,
    ) -> int:
        events: List[TimelineEvent] = []
        if parsed_data is not None:
            for supplement in parsed_data.timeline_events:
                events.append(self._timeline_event_from_parsed(supplement, context))
        if not events:
            return 0
        return self.timeline_repository.bulk_insert_events([event.to_fields() for event in events])

    @staticmethod
    def _timeline_event_from_parsed(supplement: ParsedTimelineEvent, context: ParserContext) -> TimelineEvent:
        return TimelineEvent(
            case_number=context.case_number,
            device_uid=context.device_uid,
            case_id=context.case_id,
            device_id=context.device_id,
            evidence_id=supplement.evidence_id,
            event_timestamp_utc=supplement.event_timestamp_utc,
            source="browser",
            collector_name=supplement.metadata.get("app_key", "browser"),
            artifact_type=supplement.artifact_type,
            category=supplement.category,
            event_type=supplement.event_type,
            title=supplement.title,
            description=supplement.description,
            severity=SEVERITY_INFO,
            metadata=dict(supplement.metadata),
            dedup_key=supplement.dedup_key,
        )

    def list_apps(self) -> List[Dict[str, Any]]:
        return self.browser_app_repository.list_all()

    def list_profiles(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        app_key: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        return self.profile_repository.filter(case_number=case_number, device_uid=device_uid, app_key=app_key)

    def _require_parser(self, app_key: str) -> BrowserParser:
        parser = self.registry.get(app_key)
        if parser is None:
            raise KeyError(f"No BrowserParser registered for app_key '{app_key}'")
        return parser
