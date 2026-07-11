"""Unified messaging analytics and communication graph (Phase 6.2).

Analytics reuse :class:`~database.repositories.timeline_repository.TimelineRepository`
for timeline-derived metrics where appropriate — timelines are never rebuilt here.
"""

from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from database.repositories.messaging_search_repository import MessagingSearchRepository
from database.repositories.timeline_repository import TimelineRepository


@dataclass
class CommunicationGraphNode:
    """One node in the participant ↔ conversation graph."""

    node_id: str
    node_type: str
    label: str
    app_key: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class CommunicationGraphEdge:
    """One weighted edge: participant → conversation or conversation → participant."""

    source_id: str
    target_id: str
    edge_type: str
    weight: int = 1
    app_key: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class CommunicationGraph:
    """In-memory communication graph (no UI — engine/repository only)."""

    nodes: List[CommunicationGraphNode] = field(default_factory=list)
    participant_to_conversation: List[CommunicationGraphEdge] = field(default_factory=list)
    conversation_to_participant: List[CommunicationGraphEdge] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "nodes": [asdict(node) for node in self.nodes],
            "participant_to_conversation": [asdict(edge) for edge in self.participant_to_conversation],
            "conversation_to_participant": [asdict(edge) for edge in self.conversation_to_participant],
        }


class MessagingAnalytics:
    """Cross-application messaging analytics APIs."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.repository = MessagingSearchRepository(db_path)
        self.timeline_repository = TimelineRepository(db_path)

    def summary(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Return a consolidated analytics payload for one case/device."""
        return {
            "case_number": case_number,
            "device_uid": device_uid,
            "top_contacts": self.top_contacts(case_number, device_uid),
            "most_active_conversations": self.most_active_conversations(case_number, device_uid),
            "messages_per_day": self.messages_per_day(case_number, device_uid),
            "messages_per_hour": self.messages_per_hour(case_number, device_uid),
            "media_counts": self.media_counts(case_number, device_uid),
            "attachment_statistics": self.attachment_statistics(case_number, device_uid),
            "most_common_emoji": self.most_common_emoji(case_number, device_uid),
            "call_statistics": self.call_statistics(case_number, device_uid),
            "group_statistics": self.group_statistics(case_number, device_uid),
            "application_usage": self.application_usage(case_number, device_uid),
            "conversation_durations": self.conversation_durations(case_number, device_uid),
            "timeline_messaging_events": self.timeline_messaging_event_counts(case_number, device_uid),
            "communication_graph": self.build_communication_graph(case_number, device_uid).to_dict(),
        }

    def top_contacts(self, case_number: str, device_uid: Optional[str] = None, *, limit: int = 20) -> List[Dict[str, Any]]:
        return self.repository.top_contacts(case_number, device_uid, limit=limit)

    def most_active_conversations(
        self, case_number: str, device_uid: Optional[str] = None, *, limit: int = 20
    ) -> List[Dict[str, Any]]:
        return self.repository.most_active_conversations(case_number, device_uid, limit=limit)

    def messages_per_day(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.messages_per_day(case_number, device_uid)

    def messages_per_hour(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.messages_per_hour(case_number, device_uid)

    def media_counts(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.media_counts(case_number, device_uid)

    def attachment_statistics(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        stats = self.repository.attachment_statistics(case_number, device_uid)
        stats["most_shared_file_types"] = stats.get("mime_types", [])
        return stats

    def most_common_emoji(
        self, case_number: str, device_uid: Optional[str] = None, *, limit: int = 20
    ) -> List[Dict[str, Any]]:
        return self.repository.most_common_emoji(case_number, device_uid, limit=limit)

    def call_statistics(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        return self.repository.call_statistics(case_number, device_uid)

    def group_statistics(self, case_number: str, device_uid: Optional[str] = None) -> Dict[str, Any]:
        return self.repository.group_statistics(case_number, device_uid)

    def application_usage(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.application_usage(case_number, device_uid)

    def conversation_durations(
        self, case_number: str, device_uid: Optional[str] = None, *, limit: int = 50
    ) -> List[Dict[str, Any]]:
        return self.repository.conversation_durations(case_number, device_uid, limit=limit)

    def first_and_last_contact(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.top_contacts(case_number, device_uid, limit=1000)

    def timeline_messaging_event_counts(
        self, case_number: str, device_uid: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Reuse existing timeline rows — no rebuild."""
        events = self.timeline_repository.filter(
            case_number=case_number,
            device_uid=device_uid,
            source="messaging",
            limit=10000,
        )
        counts: Dict[str, int] = {}
        for event in events:
            event_type = event.get("event_type") or "unknown"
            counts[event_type] = counts.get(event_type, 0) + 1
        return [{"event_type": key, "count": value} for key, value in sorted(counts.items())]

    def build_communication_graph(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
    ) -> CommunicationGraph:
        """Build participant ↔ conversation ↔ participant graph model."""
        graph = CommunicationGraph()
        node_index: Dict[str, CommunicationGraphNode] = {}

        def _ensure_node(node_id: str, node_type: str, label: str, app_key: Optional[str] = None) -> None:
            if node_id not in node_index:
                node = CommunicationGraphNode(node_id=node_id, node_type=node_type, label=label, app_key=app_key)
                node_index[node_id] = node
                graph.nodes.append(node)

        edges = self.repository.communication_edges(case_number, device_uid)
        for edge in edges:
            participant_key = edge.get("participant_key") or "unknown"
            conversation_id = edge["conversation_id"]
            participant_node = f"participant:{participant_key}"
            conversation_node = f"conversation:{conversation_id}"
            _ensure_node(participant_node, "participant", edge.get("participant_name") or participant_key, edge.get("app_key"))
            _ensure_node(
                conversation_node,
                "conversation",
                edge.get("conversation_name") or f"Conversation {conversation_id}",
                edge.get("app_key"),
            )
            weight = int(edge.get("message_count") or 0)
            graph.participant_to_conversation.append(
                CommunicationGraphEdge(
                    source_id=participant_node,
                    target_id=conversation_node,
                    edge_type="messaged_in",
                    weight=weight,
                    app_key=edge.get("app_key"),
                    metadata={"conversation_type": edge.get("conversation_type")},
                )
            )
            graph.conversation_to_participant.append(
                CommunicationGraphEdge(
                    source_id=conversation_node,
                    target_id=participant_node,
                    edge_type="communicated_with",
                    weight=weight,
                    app_key=edge.get("app_key"),
                )
            )

        for membership in self.repository.participant_memberships(case_number, device_uid):
            participant_key = membership.get("participant_key") or "unknown"
            conversation_id = membership["conversation_id"]
            participant_node = f"participant:{participant_key}"
            conversation_node = f"conversation:{conversation_id}"
            _ensure_node(participant_node, "participant", membership.get("display_name") or participant_key, membership.get("app_key"))
            _ensure_node(
                conversation_node,
                "conversation",
                membership.get("conversation_name") or f"Conversation {conversation_id}",
                membership.get("app_key"),
            )
            graph.participant_to_conversation.append(
                CommunicationGraphEdge(
                    source_id=participant_node,
                    target_id=conversation_node,
                    edge_type="member_of",
                    weight=1,
                    app_key=membership.get("app_key"),
                    metadata={"conversation_type": membership.get("conversation_type")},
                )
            )

        return graph

    def most_connected_contacts(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        *,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        graph = self.build_communication_graph(case_number, device_uid)
        scores: Dict[str, Dict[str, Any]] = {}
        for edge in graph.participant_to_conversation:
            if not edge.source_id.startswith("participant:"):
                continue
            key = edge.source_id
            entry = scores.setdefault(key, {"participant_key": key.replace("participant:", "", 1), "connection_count": 0, "message_weight": 0})
            entry["connection_count"] += 1
            entry["message_weight"] += edge.weight
        ranked = sorted(scores.values(), key=lambda item: (item["message_weight"], item["connection_count"]), reverse=True)
        return ranked[:limit]

    def shared_groups(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        memberships = self.repository.participant_memberships(case_number, device_uid)
        by_conversation: Dict[int, List[str]] = {}
        names: Dict[int, str] = {}
        for row in memberships:
            if row.get("conversation_type") not in ("group", "channel"):
                continue
            cid = int(row["conversation_id"])
            names[cid] = row.get("conversation_name") or str(cid)
            by_conversation.setdefault(cid, []).append(row.get("participant_key") or row.get("display_name") or "")

        shared: List[Dict[str, Any]] = []
        conversation_ids = list(by_conversation.keys())
        for index, left_id in enumerate(conversation_ids):
            left_set = set(by_conversation[left_id])
            for right_id in conversation_ids[index + 1 :]:
                overlap = sorted(left_set & set(by_conversation[right_id]))
                if len(overlap) >= 2:
                    shared.append(
                        {
                            "conversation_a": names.get(left_id),
                            "conversation_b": names.get(right_id),
                            "shared_participants": overlap,
                            "shared_count": len(overlap),
                        }
                    )
        return shared

    def communication_frequency(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        return self.repository.communication_edges(case_number, device_uid)

    def conversation_density(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        durations = self.conversation_durations(case_number, device_uid, limit=1000)
        enriched: List[Dict[str, Any]] = []
        for row in durations:
            message_count = int(row.get("message_count") or 0)
            enriched.append({**row, "density_score": message_count})
        return sorted(enriched, key=lambda item: item["density_score"], reverse=True)

    def export_summary_json(
        self,
        destination: Union[str, Path],
        case_number: str,
        device_uid: Optional[str] = None,
    ) -> Dict[str, Any]:
        path = Path(destination)
        payload = self.summary(case_number, device_uid)
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return {"path": str(path), "format": "json"}

    def export_summary_csv(
        self,
        destination: Union[str, Path],
        case_number: str,
        device_uid: Optional[str] = None,
    ) -> Dict[str, Any]:
        path = Path(destination)
        summary = self.summary(case_number, device_uid)
        rows: List[Dict[str, Any]] = []
        for contact in summary.get("top_contacts", []):
            rows.append({"section": "top_contacts", **contact})
        for conversation in summary.get("most_active_conversations", []):
            rows.append({"section": "most_active_conversations", **conversation})
        for app in summary.get("application_usage", []):
            rows.append({"section": "application_usage", **app})

        if not rows:
            rows.append({"section": "summary", "case_number": case_number})

        fieldnames = sorted({key for row in rows for key in row.keys()})
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        return {"path": str(path), "format": "csv", "exported": len(rows)}
