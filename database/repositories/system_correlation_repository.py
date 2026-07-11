"""SQL for cross-domain system artifact correlation (Phase 7.3.3).

Mirrors :class:`~database.repositories.browser_correlation_repository.BrowserCorrelationRepository`:
every query here is read-only, scoped by ``case_number``/``device_uid``,
and safe to call before any parser has ever run (it simply returns no rows
until the relevant tables are populated).
"""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from database.mft_database import MFTDatabase, get_db


class SystemCorrelationRepository:
    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db = MFTDatabase(db_path) if db_path else get_db()

    def _connect(self) -> sqlite3.Connection:
        return self.db._connect()

    def _scope(self, case_number: str, device_uid: Optional[str], alias: str = "") -> Tuple[str, List[Any]]:
        prefix = f"{alias}." if alias else ""
        clauses = [f"{prefix}case_number = ?"]
        params: List[Any] = [case_number]
        if device_uid:
            clauses.append(f"{prefix}device_uid = ?")
            params.append(device_uid)
        return " AND ".join(clauses), params

    def downloads_to_browser_downloads(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        """Match system-level downloaded files against per-browser download history by filename.

        ``browser_downloads.target_path`` is the browser's own (possibly
        Windows- or Unix-style) full path; rather than trying to compute a
        SQL "basename", this matches whenever the target path *ends with*
        the system-parsed file name (with either path separator), or
        equals it outright.
        """
        scope_d, params_d = self._scope(case_number, device_uid, "d")
        scope_b, params_b = self._scope(case_number, device_uid, "b")
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT d.download_id, d.file_name, d.file_path, d.file_size, d.modified_time,
                       b.app_key, b.url, b.target_path, b.start_time, b.state
                FROM downloads_metadata d
                JOIN browser_downloads b
                  ON {scope_b}
                 AND (
                        LOWER(b.target_path) = LOWER(d.file_name)
                        OR LOWER(b.target_path) LIKE '%/' || LOWER(d.file_name)
                        OR LOWER(b.target_path) LIKE '%\\' || LOWER(d.file_name)
                     )
                WHERE {scope_d}
                ORDER BY d.modified_time DESC
                """,
                (*params_b, *params_d),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def media_to_messaging_attachments(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        """Match generic gallery media files against messaging attachments by filename."""
        scope_me, params_me = self._scope(case_number, device_uid, "me")
        scope_m, params_m = self._scope(case_number, device_uid, "m")
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT me.media_id, me.file_name, me.media_type, me.file_size,
                       a.attachment_id, a.mime_type, a.message_id, m.conversation_id, m.app_key, m.timestamp_utc
                FROM media_metadata me
                JOIN attachments a ON LOWER(a.filename) = LOWER(me.file_name)
                JOIN messages m ON m.message_id = a.message_id AND {scope_m}
                WHERE {scope_me}
                ORDER BY m.timestamp_utc DESC
                """,
                (*params_m, *params_me),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def media_to_gallery_evidence(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        """Link parsed media metadata rows back to their raw ``evidence`` row."""
        scope, params = self._scope(case_number, device_uid, "me")
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT me.media_id, me.file_name, me.media_type, me.file_size, me.evidence_id,
                       e.id AS evidence_row_id, e.category, e.sha256, e.acquired_time
                FROM media_metadata me
                LEFT JOIN evidence e
                  ON e.id = me.evidence_id
                  OR (e.case_number = me.case_number AND e.device_uid = me.device_uid AND LOWER(e.filename) = LOWER(me.file_name))
                WHERE {scope}
                ORDER BY me.modified_time DESC
                """,
                params,
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def accounts_to_installed_applications(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        """Match account types (e.g. ``com.whatsapp``) to installed packages sharing that namespace."""
        scope_a, params_a = self._scope(case_number, device_uid, "acc")
        scope_p, params_p = self._scope(case_number, device_uid, "app")
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT acc.account_id, acc.account_name, acc.account_type,
                       app.application_id, app.package_name, app.app_label
                FROM accounts acc
                JOIN installed_applications app
                  ON {scope_p}
                 AND (LOWER(app.package_name) = LOWER(acc.account_type) OR LOWER(app.package_name) LIKE LOWER(acc.account_type) || '%')
                WHERE {scope_a}
                ORDER BY acc.account_name
                """,
                (*params_p, *params_a),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def downloads_to_messaging_attachments(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        """Match system-level downloaded files against messaging attachments by filename."""
        scope_d, params_d = self._scope(case_number, device_uid, "d")
        scope_m, params_m = self._scope(case_number, device_uid, "m")
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT d.download_id, d.file_name, d.file_path, d.file_size, d.modified_time,
                       a.attachment_id, a.mime_type, a.message_id, m.conversation_id, m.app_key, m.timestamp_utc
                FROM downloads_metadata d
                JOIN attachments a ON LOWER(a.filename) = LOWER(d.file_name)
                JOIN messages m ON m.message_id = a.message_id AND {scope_m}
                WHERE {scope_d}
                ORDER BY m.timestamp_utc DESC
                """,
                (*params_m, *params_d),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def media_to_browser_downloads(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        """Match gallery media files against per-browser download history by filename.

        Mirrors :meth:`downloads_to_browser_downloads`'s "ends with" match
        against ``browser_downloads.target_path`` -- a photo/video the user
        saved from the browser shows up in both ``media_metadata`` (via the
        system framework's Media collector) and ``browser_downloads`` (via
        the Browser Framework), so this links the two without re-reading
        any file.
        """
        scope_me, params_me = self._scope(case_number, device_uid, "me")
        scope_b, params_b = self._scope(case_number, device_uid, "b")
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT me.media_id, me.file_name, me.media_type, me.file_size, me.modified_time,
                       b.app_key, b.url, b.target_path, b.start_time, b.state
                FROM media_metadata me
                JOIN browser_downloads b
                  ON {scope_b}
                 AND (
                        LOWER(b.target_path) = LOWER(me.file_name)
                        OR LOWER(b.target_path) LIKE '%/' || LOWER(me.file_name)
                        OR LOWER(b.target_path) LIKE '%\\' || LOWER(me.file_name)
                     )
                WHERE {scope_me}
                ORDER BY me.modified_time DESC
                """,
                (*params_b, *params_me),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def accounts_to_messaging_applications(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        """Match account types to the messaging app conversations they authenticate.

        Unlike :meth:`accounts_to_installed_applications` (any installed
        package sharing the account type's namespace), this narrows to the
        actual Messaging Framework ``app_key`` values so only genuine
        messaging accounts (WhatsApp/Telegram/Signal/Instagram/Messenger)
        are matched, each paired with how many messages that conversation
        holds.
        """
        scope_a, params_a = self._scope(case_number, device_uid, "acc")
        scope_c, params_c = self._scope(case_number, device_uid, "c")
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT acc.account_id, acc.account_name, acc.account_type,
                       c.conversation_id, c.app_key, c.conversation_name,
                       (SELECT COUNT(*) FROM messages msg WHERE msg.conversation_id = c.conversation_id) AS message_count
                FROM accounts acc
                JOIN conversations c
                  ON {scope_c}
                 AND (
                        (LOWER(acc.account_type) LIKE '%whatsapp%' AND c.app_key LIKE 'whatsapp%')
                        OR (LOWER(acc.account_type) LIKE '%telegram%' AND c.app_key LIKE 'telegram%')
                        OR (LOWER(acc.account_type) LIKE '%signal%' AND c.app_key LIKE 'signal%')
                        OR (LOWER(acc.account_type) LIKE '%instagram%' AND c.app_key LIKE 'instagram%')
                        OR (
                            (LOWER(acc.account_type) LIKE '%messenger%' OR LOWER(acc.account_type) LIKE '%orca%')
                            AND c.app_key LIKE 'messenger%'
                        )
                     )
                WHERE {scope_a}
                ORDER BY acc.account_name, c.app_key
                """,
                (*params_c, *params_a),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def wifi_to_browser_timeline(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        """Pair a Wi-Fi network's ``last_connected`` day with same-day browser timeline activity.

        Correlated by calendar day (not a tighter time window) since a
        Wi-Fi association event and browser activity are two independent,
        best-effort-timestamped observations -- day-level correlation is
        the only granularity that does not overstate precision neither
        source actually has.
        """
        scope_w, params_w = self._scope(case_number, device_uid, "w")
        scope_t, params_t = self._scope(case_number, device_uid, "t")
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT w.wifi_id, w.ssid, w.security_type, w.last_connected,
                       t.event_type, t.title, t.event_timestamp_utc, t.dedup_key
                FROM wifi_networks w
                JOIN timeline_events t
                  ON {scope_t}
                 AND t.source = 'browser'
                 AND substr(t.event_timestamp_utc, 1, 10) = substr(w.last_connected, 1, 10)
                WHERE {scope_w} AND w.last_connected IS NOT NULL
                ORDER BY w.last_connected DESC
                """,
                (*params_t, *params_w),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def sim_to_device_profile(self, case_number: str, device_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        """Pair each SIM record with the device's own profile (``device_information``)."""
        scope_s, params_s = self._scope(case_number, device_uid, "s")
        scope_d, params_d = self._scope(case_number, device_uid, "d")
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT s.sim_id, s.carrier_name, s.sim_serial, s.sim_state, s.phone_number,
                       d.info_key, d.info_value
                FROM sim_information s
                JOIN device_information d ON {scope_d}
                WHERE {scope_s}
                ORDER BY s.sim_id, d.info_key
                """,
                (*params_d, *params_s),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()
