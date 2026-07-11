"""Repository for Phase 7.5 forensic trail tables.

All SQL for ``forensic_trails``, ``trail_steps``, and ``trail_artifact_links``
lives here -- :mod:`core.trail` never runs raw queries.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from database.mft_database import MFTDatabase, get_db


@dataclass
class TrailSearchFilters:
    case_number: Optional[str] = None
    device_uid: Optional[str] = None
    trail_type: Optional[str] = None
    keyword: Optional[str] = None
    file_name: Optional[str] = None
    application: Optional[str] = None
    participant: Optional[str] = None
    browser_url: Optional[str] = None
    ssid: Optional[str] = None
    bluetooth_device: Optional[str] = None
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    min_confidence: Optional[float] = None
    limit: int = 50
    offset: int = 0


class TrailRepository:
    """CRUD, search, and analytics queries for reconstructed forensic trails."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self) -> sqlite3.Connection:
        return self.db._connect()

    @staticmethod
    def _now() -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def find_trail_by_external_id(
        self, case_number: str, device_uid: str, external_trail_id: str
    ) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT * FROM forensic_trails
                WHERE case_number = ? AND device_uid = ? AND external_trail_id = ?
                """,
                (case_number, device_uid, external_trail_id),
            ).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def upsert_trail(self, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        existing = self.find_trail_by_external_id(
            fields["case_number"], fields["device_uid"], fields["external_trail_id"]
        )
        payload = dict(fields)
        payload.setdefault("created_at", self._now())
        if existing is None:
            conn = self._connect()
            try:
                columns = ", ".join(payload.keys())
                placeholders = ", ".join("?" for _ in payload)
                cursor = conn.execute(
                    f"INSERT INTO forensic_trails ({columns}) VALUES ({placeholders})",
                    tuple(payload.values()),
                )
                conn.commit()
                row = conn.execute(
                    "SELECT * FROM forensic_trails WHERE trail_id = ?", (cursor.lastrowid,)
                ).fetchone()
                return dict(row), True
            finally:
                conn.close()

        updatable = {
            key: value
            for key, value in payload.items()
            if key not in {"case_number", "device_uid", "external_trail_id", "created_at"}
        }
        conn = self._connect()
        try:
            assignments = ", ".join(f"{column} = ?" for column in updatable)
            conn.execute(
                f"UPDATE forensic_trails SET {assignments} WHERE trail_id = ?",
                (*updatable.values(), existing["trail_id"]),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM forensic_trails WHERE trail_id = ?", (existing["trail_id"],)
            ).fetchone()
            return dict(row), False
        finally:
            conn.close()

    def replace_trail_steps(self, trail_id: int, steps: List[Dict[str, Any]]) -> None:
        conn = self._connect()
        try:
            conn.execute("DELETE FROM trail_steps WHERE trail_id = ?", (trail_id,))
            for order, step in enumerate(steps, start=1):
                payload = dict(step)
                payload["trail_id"] = trail_id
                payload["step_order"] = order
                payload.setdefault("created_at", self._now())
                columns = ", ".join(payload.keys())
                placeholders = ", ".join("?" for _ in payload)
                conn.execute(
                    f"INSERT INTO trail_steps ({columns}) VALUES ({placeholders})",
                    tuple(payload.values()),
                )
            conn.commit()
        finally:
            conn.close()

    def replace_trail_links(self, trail_id: int, links: List[Dict[str, Any]]) -> None:
        conn = self._connect()
        try:
            conn.execute("DELETE FROM trail_artifact_links WHERE trail_id = ?", (trail_id,))
            for link in links:
                payload = dict(link)
                payload["trail_id"] = trail_id
                payload.setdefault("created_at", self._now())
                columns = ", ".join(payload.keys())
                placeholders = ", ".join("?" for _ in payload)
                conn.execute(
                    f"INSERT INTO trail_artifact_links ({columns}) VALUES ({placeholders})",
                    tuple(payload.values()),
                )
            conn.commit()
        finally:
            conn.close()

    def get_trail(self, trail_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM forensic_trails WHERE trail_id = ?", (trail_id,)).fetchone()
            return None if row is None else dict(row)
        finally:
            conn.close()

    def list_steps(self, trail_id: int) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM trail_steps WHERE trail_id = ? ORDER BY step_order ASC", (trail_id,)
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def list_links(self, trail_id: int) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM trail_artifact_links WHERE trail_id = ? ORDER BY link_id ASC", (trail_id,)
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def filter_trails(
        self,
        *,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        trail_type: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        min_confidence: Optional[float] = None,
        limit: Optional[int] = None,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if case_number:
            clauses.append("case_number = ?")
            params.append(case_number)
        if device_uid:
            clauses.append("device_uid = ?")
            params.append(device_uid)
        if trail_type:
            clauses.append("trail_type = ?")
            params.append(trail_type)
        if date_from:
            clauses.append("start_time >= ?")
            params.append(date_from)
        if date_to:
            clauses.append("end_time <= ?")
            params.append(date_to)
        if min_confidence is not None:
            clauses.append("confidence_score >= ?")
            params.append(min_confidence)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        limit_clause = ""
        if limit is not None:
            limit_clause = " LIMIT ? OFFSET ?"
            params.extend([limit, offset])
        conn = self._connect()
        try:
            rows = conn.execute(
                f"SELECT * FROM forensic_trails {where} ORDER BY start_time DESC{limit_clause}",
                params,
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def count_trails(self, filters: TrailSearchFilters) -> int:
        clauses: List[str] = []
        params: List[Any] = []
        if filters.case_number:
            clauses.append("t.case_number = ?")
            params.append(filters.case_number)
        if filters.device_uid:
            clauses.append("t.device_uid = ?")
            params.append(filters.device_uid)
        if filters.trail_type:
            clauses.append("t.trail_type = ?")
            params.append(filters.trail_type)
        if filters.date_from:
            clauses.append("t.start_time >= ?")
            params.append(filters.date_from)
        if filters.date_to:
            clauses.append("t.end_time <= ?")
            params.append(filters.date_to)
        if filters.min_confidence is not None:
            clauses.append("t.confidence_score >= ?")
            params.append(filters.min_confidence)
        if filters.application:
            clauses.append("(t.primary_application LIKE ? OR t.related_applications LIKE ?)")
            params.extend([f"%{filters.application}%", f"%{filters.application}%"])
        keyword = filters.keyword or filters.file_name
        join_steps = ""
        if keyword:
            join_steps = " JOIN trail_steps s ON s.trail_id = t.trail_id "
            clauses.append("(s.title LIKE ? OR s.description LIKE ? OR t.metadata_json LIKE ?)")
            params.extend([f"%{keyword}%", f"%{keyword}%", f"%{keyword}%"])
        if filters.browser_url:
            join_steps = join_steps or " JOIN trail_steps s ON s.trail_id = t.trail_id "
            clauses.append("(s.description LIKE ? OR s.metadata_json LIKE ?)")
            params.extend([f"%{filters.browser_url}%", f"%{filters.browser_url}%"])
        if filters.ssid:
            clauses.append("(t.metadata_json LIKE ? OR t.trail_type = 'network')")
            params.append(f"%{filters.ssid}%")
        if filters.bluetooth_device:
            clauses.append("t.metadata_json LIKE ?")
            params.append(f"%{filters.bluetooth_device}%")
        if filters.participant:
            clauses.append("t.metadata_json LIKE ?")
            params.append(f"%{filters.participant}%")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = self._connect()
        try:
            row = conn.execute(
                f"SELECT COUNT(DISTINCT t.trail_id) FROM forensic_trails t {join_steps} {where}",
                params,
            ).fetchone()
            return int(row[0])
        finally:
            conn.close()

    def search(self, filters: TrailSearchFilters) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if filters.case_number:
            clauses.append("t.case_number = ?")
            params.append(filters.case_number)
        if filters.device_uid:
            clauses.append("t.device_uid = ?")
            params.append(filters.device_uid)
        if filters.trail_type:
            clauses.append("t.trail_type = ?")
            params.append(filters.trail_type)
        if filters.date_from:
            clauses.append("t.start_time >= ?")
            params.append(filters.date_from)
        if filters.date_to:
            clauses.append("t.end_time <= ?")
            params.append(filters.date_to)
        if filters.min_confidence is not None:
            clauses.append("t.confidence_score >= ?")
            params.append(filters.min_confidence)
        if filters.application:
            clauses.append("(t.primary_application LIKE ? OR t.related_applications LIKE ?)")
            params.extend([f"%{filters.application}%", f"%{filters.application}%"])
        keyword = filters.keyword or filters.file_name
        join_steps = ""
        if keyword:
            join_steps = " JOIN trail_steps s ON s.trail_id = t.trail_id "
            clauses.append("(s.title LIKE ? OR s.description LIKE ? OR t.metadata_json LIKE ?)")
            params.extend([f"%{keyword}%", f"%{keyword}%", f"%{keyword}%"])
        if filters.browser_url:
            join_steps = join_steps or " JOIN trail_steps s ON s.trail_id = t.trail_id "
            clauses.append("(s.description LIKE ? OR s.metadata_json LIKE ?)")
            params.extend([f"%{filters.browser_url}%", f"%{filters.browser_url}%"])
        if filters.ssid:
            clauses.append("(t.metadata_json LIKE ? OR t.trail_type = 'network')")
            params.append(f"%{filters.ssid}%")
        if filters.bluetooth_device:
            clauses.append("t.metadata_json LIKE ?")
            params.append(f"%{filters.bluetooth_device}%")
        if filters.participant:
            clauses.append("t.metadata_json LIKE ?")
            params.append(f"%{filters.participant}%")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT DISTINCT t.* FROM forensic_trails t
                {join_steps}
                {where}
                ORDER BY t.start_time DESC
                LIMIT ? OFFSET ?
                """,
                (*params, filters.limit, filters.offset),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def count_by_trail_type(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        clauses = ["case_number = ?"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append("device_uid = ?")
            params.append(device_uid)
        where = " AND ".join(clauses)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT trail_type, COUNT(*) AS trail_count,
                       AVG(confidence_score) AS avg_confidence,
                       SUM(evidence_count) AS total_evidence
                FROM forensic_trails
                WHERE {where}
                GROUP BY trail_type
                ORDER BY trail_count DESC
                """,
                params,
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def activity_frequency(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        clauses = ["case_number = ?"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append("device_uid = ?")
            params.append(device_uid)
        where = " AND ".join(clauses)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT substr(start_time, 1, 10) AS activity_date, COUNT(*) AS trail_count
                FROM forensic_trails
                WHERE {where} AND start_time IS NOT NULL
                GROUP BY activity_date
                ORDER BY activity_date ASC
                """,
                params,
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def application_usage(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        clauses = ["case_number = ?", "primary_application IS NOT NULL"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append("device_uid = ?")
            params.append(device_uid)
        where = " AND ".join(clauses)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT primary_application, COUNT(*) AS trail_count,
                       AVG(confidence_score) AS avg_confidence
                FROM forensic_trails
                WHERE {where}
                GROUP BY primary_application
                ORDER BY trail_count DESC
                """,
                params,
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def trails_by_type_summary(
        self, case_number: str, device_uid: Optional[str], trail_type: str
    ) -> Dict[str, Any]:
        clauses = ["case_number = ?", "trail_type = ?"]
        params: List[Any] = [case_number, trail_type]
        if device_uid:
            clauses.append("device_uid = ?")
            params.append(device_uid)
        where = " AND ".join(clauses)
        conn = self._connect()
        try:
            row = conn.execute(
                f"""
                SELECT COUNT(*) AS trail_count,
                       AVG(confidence_score) AS avg_confidence,
                       SUM(evidence_count) AS total_evidence
                FROM forensic_trails
                WHERE {where}
                """,
                params,
            ).fetchone()
            return dict(row) if row else {"trail_count": 0, "avg_confidence": 0.0, "total_evidence": 0}
        finally:
            conn.close()
