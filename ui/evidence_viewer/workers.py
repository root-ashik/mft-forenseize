"""Background workers for the Evidence Viewer."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from PySide6.QtCore import QObject, Signal


class EvidenceQueryWorker(QObject):
    """Load evidence IDs and stats off the UI thread."""

    finished = Signal(list, int, dict)
    failed = Signal(str)

    def __init__(
        self,
        repository: Any,
        *,
        case_number: str,
        device_uid: Optional[str],
        query_kwargs: Dict[str, Any],
        order_by: str,
    ) -> None:
        super().__init__()
        self.repository = repository
        self.case_number = case_number
        self.device_uid = device_uid
        self.query_kwargs = query_kwargs
        self.order_by = order_by

    def run(self) -> None:
        try:
            total = self.repository.count(
                case_number=self.case_number,
                device_uid=self.device_uid,
                **self.query_kwargs,
            )
            ids = self.repository.list_ids(
                case_number=self.case_number,
                device_uid=self.device_uid,
                order_by=self.order_by,
                **self.query_kwargs,
            )
            stats = self.repository.aggregate_stats(
                case_number=self.case_number,
                device_uid=self.device_uid,
                **self.query_kwargs,
            )
            self.finished.emit(ids, total, stats)
        except Exception as exc:
            self.failed.emit(str(exc))


class EvidenceChunkWorker(QObject):
    """Fetch a window of evidence rows for virtual scrolling."""

    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, repository: Any, evidence_ids: List[int]) -> None:
        super().__init__()
        self.repository = repository
        self.evidence_ids = evidence_ids

    def run(self) -> None:
        try:
            rows = self.repository.find_many_by_ids(self.evidence_ids)
            self.finished.emit(rows)
        except Exception as exc:
            self.failed.emit(str(exc))
