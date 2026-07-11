"""Repository for unified system artifact search queries (Phase 7.3.1 scaffolding).

Only basic cross-table search scaffolding exists in this phase -- there are
no parsers yet, so every table this repository queries is empty. The shape
mirrors :class:`~database.repositories.browser_search_repository.BrowserSearchRepository`
so future artifact types slot in without redesigning the search contract.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from database.mft_database import MFTDatabase, get_db

_DEFAULT_ORDER_BY = "event_time DESC"


@dataclass
class SystemSearchFilters:
    case_number: Optional[str] = None
    device_uid: Optional[str] = None
    source_key: Optional[str] = None
    keyword: Optional[str] = None
    artifact_type: Optional[str] = None
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    evidence_id: Optional[int] = None
    source_id: Optional[int] = None


class SystemSearchRepository:
    """Indexed search SQL over normalized system artifact tables.

    Each ``_..._SELECT`` projects one artifact table onto the common
    ``(artifact_id, artifact_type, case_number, device_uid, source_key,
    source_id, primary_text, secondary_text, event_time, evidence_id)``
    shape so :meth:`search`/:meth:`count` can ``UNION ALL`` across all of
    them, exactly like the Browser Framework's search repository.
    """

    _APPLICATION_SELECT = """
        SELECT application_id AS artifact_id, 'application' AS artifact_type, case_number, device_uid, source_key, source_id,
               package_name AS primary_text, app_label AS secondary_text, COALESCE(update_time, install_time) AS event_time,
               evidence_id
        FROM installed_applications
    """
    _PERMISSION_SELECT = """
        SELECT permission_id AS artifact_id, 'permission' AS artifact_type, case_number, device_uid, source_key, source_id,
               permission_name AS primary_text, package_name AS secondary_text, created_at AS event_time, evidence_id
        FROM application_permissions
    """
    _DEVICE_SELECT = """
        SELECT device_info_id AS artifact_id, 'device_info' AS artifact_type, case_number, device_uid, source_key, source_id,
               info_key AS primary_text, info_value AS secondary_text, captured_time AS event_time, evidence_id
        FROM device_information
    """
    _STORAGE_SELECT = """
        SELECT storage_id AS artifact_id, 'storage' AS artifact_type, case_number, device_uid, source_key, source_id,
               volume_label AS primary_text, mount_path AS secondary_text, created_at AS event_time, evidence_id
        FROM storage_information
    """
    _WIFI_SELECT = """
        SELECT wifi_id AS artifact_id, 'wifi' AS artifact_type, case_number, device_uid, source_key, source_id,
               ssid AS primary_text, security_type AS secondary_text, last_connected AS event_time, evidence_id
        FROM wifi_networks
    """
    _BLUETOOTH_SELECT = """
        SELECT bluetooth_id AS artifact_id, 'bluetooth' AS artifact_type, case_number, device_uid, source_key, source_id,
               COALESCE(device_name, device_address) AS primary_text, device_address AS secondary_text,
               last_connected AS event_time, evidence_id
        FROM bluetooth_devices
    """
    _ACCOUNT_SELECT = """
        SELECT account_id AS artifact_id, 'account' AS artifact_type, case_number, device_uid, source_key, source_id,
               account_name AS primary_text, account_type AS secondary_text, created_at AS event_time, evidence_id
        FROM accounts
    """
    _SIM_SELECT = """
        SELECT sim_id AS artifact_id, 'sim' AS artifact_type, case_number, device_uid, source_key, source_id,
               carrier_name AS primary_text, phone_number AS secondary_text, created_at AS event_time, evidence_id
        FROM sim_information
    """
    _DOWNLOAD_SELECT = """
        SELECT download_id AS artifact_id, 'download' AS artifact_type, case_number, device_uid, source_key, source_id,
               file_name AS primary_text, file_path AS secondary_text, modified_time AS event_time, evidence_id
        FROM downloads_metadata
    """
    _DOCUMENT_SELECT = """
        SELECT document_id AS artifact_id, 'document' AS artifact_type, case_number, device_uid, source_key, source_id,
               file_name AS primary_text, file_path AS secondary_text, COALESCE(modified_time, created_time) AS event_time, evidence_id
        FROM recent_documents
    """
    _MEDIA_SELECT = """
        SELECT media_id AS artifact_id, 'media' AS artifact_type, case_number, device_uid, source_key, source_id,
               file_name AS primary_text, file_path AS secondary_text, COALESCE(modified_time, created_time) AS event_time, evidence_id
        FROM media_metadata
    """

    _SELECT_MAP = {
        "application": _APPLICATION_SELECT,
        "permission": _PERMISSION_SELECT,
        "device_info": _DEVICE_SELECT,
        "storage": _STORAGE_SELECT,
        "wifi": _WIFI_SELECT,
        "bluetooth": _BLUETOOTH_SELECT,
        "account": _ACCOUNT_SELECT,
        "sim": _SIM_SELECT,
        "download": _DOWNLOAD_SELECT,
        "document": _DOCUMENT_SELECT,
        "media": _MEDIA_SELECT,
    }

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self) -> sqlite3.Connection:
        return self.db._connect()

    def _selects(self, filters: SystemSearchFilters) -> List[str]:
        artifact_type = (filters.artifact_type or "").lower()
        if artifact_type:
            select = self._SELECT_MAP.get(artifact_type)
            return [select] if select else []
        return list(self._SELECT_MAP.values())

    def _build_where(self, filters: SystemSearchFilters) -> Tuple[List[str], List[Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if filters.case_number:
            clauses.append("case_number = ?")
            params.append(filters.case_number)
        if filters.device_uid:
            clauses.append("device_uid = ?")
            params.append(filters.device_uid)
        if filters.source_key:
            clauses.append("source_key = ?")
            params.append(filters.source_key)
        if filters.evidence_id is not None:
            clauses.append("evidence_id = ?")
            params.append(filters.evidence_id)
        if filters.source_id is not None:
            clauses.append("source_id = ?")
            params.append(filters.source_id)
        return clauses, params

    def _keyword_clause(self, filters: SystemSearchFilters) -> Tuple[str, List[Any]]:
        if not filters.keyword:
            return "", []
        like = f"%{filters.keyword}%"
        return "(primary_text LIKE ? OR secondary_text LIKE ?)", [like, like]

    def search(
        self,
        filters: SystemSearchFilters,
        *,
        limit: int = 50,
        offset: int = 0,
        order_by: str = _DEFAULT_ORDER_BY,
    ) -> List[Dict[str, Any]]:
        selects = self._selects(filters)
        if not selects:
            return []
        union_sql = " UNION ALL ".join(selects)
        clauses, params = self._build_where(filters)
        keyword_sql, keyword_params = self._keyword_clause(filters)
        if keyword_sql:
            clauses.append(keyword_sql)
            params.extend(keyword_params)
        if filters.date_from:
            clauses.append("event_time >= ?")
            params.append(filters.date_from)
        if filters.date_to:
            clauses.append("event_time <= ?")
            params.append(filters.date_to)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM ({union_sql}) AS system_hits {where} ORDER BY {order_by} LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        conn = self._connect()
        try:
            rows = conn.execute(sql, params).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def count(self, filters: SystemSearchFilters) -> int:
        selects = self._selects(filters) or list(self._SELECT_MAP.values())
        union_sql = " UNION ALL ".join(selects)
        clauses, params = self._build_where(filters)
        keyword_sql, keyword_params = self._keyword_clause(filters)
        if keyword_sql:
            clauses.append(keyword_sql)
            params.extend(keyword_params)
        if filters.artifact_type:
            clauses.append("artifact_type = ?")
            params.append(filters.artifact_type.lower())
        if filters.date_from:
            clauses.append("event_time >= ?")
            params.append(filters.date_from)
        if filters.date_to:
            clauses.append("event_time <= ?")
            params.append(filters.date_to)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT COUNT(*) AS total FROM ({union_sql}) AS system_hits {where}"
        conn = self._connect()
        try:
            row = conn.execute(sql, params).fetchone()
            return int(row["total"])
        finally:
            conn.close()
