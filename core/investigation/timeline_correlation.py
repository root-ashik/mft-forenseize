"""Cross-domain timeline event clustering (Phase 7.4).

``TimelineCorrelation`` never queries ``timeline_events`` directly -- every
event comes from the existing :class:`~core.timeline.engine.TimelineEngine`,
which already spans every ``source`` (``messaging``/``browser``/``system``/
evidence/acquisition/device lifecycle) in one table. What's new here is a
pure-Python, best-effort heuristic on top of that: grouping consecutive
events into "bursts" of cross-framework activity that happened close
together in time (e.g. a Wi-Fi connect, a browser download, and a message
sent within minutes of each other) -- a signal no existing module surfaces
today.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from core.investigation.models import EventCluster
from core.timeline.engine import TimelineEngine

#: Minimum number of events (all sharing a common time window) for a
#: cluster to be worth reporting at all -- a single isolated event is
#: never a "cluster".
_MIN_CLUSTER_EVENTS = 2


def _parse_timestamp(value: Optional[str]) -> Optional[datetime]:
    """Best-effort timestamp parse; ``None`` (never a crash) for anything unparseable."""
    if not value:
        return None
    text = value.strip()
    candidates = [text, text.replace("Z", "+00:00"), text.replace("T", " ")]
    for candidate in candidates:
        try:
            return datetime.fromisoformat(candidate)
        except ValueError:
            continue
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


class TimelineCorrelation:
    """Detect bursts of cross-framework activity and find events near a reference time."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self._timeline = TimelineEngine(db_path)

    def find_event_clusters(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        *,
        window_minutes: int = 5,
        min_domains: int = 2,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> List[EventCluster]:
        """Group timeline events into bursts where consecutive events are within ``window_minutes``.

        Only bursts spanning at least ``min_domains`` distinct ``source``
        values are returned -- three ``messaging`` events five minutes
        apart are just an active conversation, not a cross-framework
        signal; a ``system`` Wi-Fi connect immediately followed by a
        ``browser`` download is. This is an explicitly best-effort
        heuristic (fixed window/threshold, no statistical scoring), the
        same "never fabricated, never more precise than the data allows"
        spirit used throughout the System Framework's correlation methods.
        """
        filters: Dict[str, Any] = {}
        if date_from:
            filters["date_from"] = date_from
        if date_to:
            filters["date_to"] = date_to
        rows = self._timeline.search(
            case_number=case_number, device_uid=device_uid, order_by="event_timestamp_utc ASC", **filters
        )

        timestamped: List[tuple] = []
        for row in rows:
            when = _parse_timestamp(row.get("event_timestamp_utc"))
            if when is not None:
                timestamped.append((when, row))

        window = timedelta(minutes=window_minutes)
        clusters: List[EventCluster] = []
        current: List[tuple] = []

        def flush() -> None:
            if len(current) < _MIN_CLUSTER_EVENTS:
                return
            domains = sorted({row.get("source") for _, row in current if row.get("source")})
            if len(domains) < min_domains:
                return
            clusters.append(
                EventCluster(
                    start_time=current[0][1].get("event_timestamp_utc", ""),
                    end_time=current[-1][1].get("event_timestamp_utc", ""),
                    domains=domains,
                    event_count=len(current),
                    events=[row for _, row in current],
                )
            )

        last_time: Optional[datetime] = None
        for when, row in timestamped:
            if current and last_time is not None and (when - last_time) > window:
                flush()
                current = []
            current.append((when, row))
            last_time = when
        flush()

        return clusters

    def events_near(
        self,
        case_number: str,
        device_uid: Optional[str],
        timestamp: str,
        *,
        window_minutes: int = 5,
    ) -> List[Dict[str, Any]]:
        """Every timeline event (any domain) within ``window_minutes`` of ``timestamp``.

        A convenience for "what else happened right before/after this
        specific event" investigative workflows, without having to
        manually compute a date range.
        """
        reference = _parse_timestamp(timestamp)
        if reference is None:
            return []
        window = timedelta(minutes=window_minutes)
        date_from = (reference - window).isoformat(sep=" ")
        date_to = (reference + window).isoformat(sep=" ")
        return self._timeline.search(
            case_number=case_number,
            device_uid=device_uid,
            date_from=date_from,
            date_to=date_to,
            order_by="event_timestamp_utc ASC",
        )
