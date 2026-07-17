import sqlite3
from pathlib import Path
from typing import Optional


class MFTDatabase:
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = Path(db_path) if db_path else Path(__file__).resolve().parent.parent / "database" / "mft_evidence.db"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _initialize_schema(self) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cases (
                    case_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_number TEXT UNIQUE NOT NULL,
                    case_name TEXT NOT NULL,
                    examiner_name TEXT NOT NULL,
                    organization TEXT,
                    description TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS devices (
                    device_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_id INTEGER NOT NULL,
                    device_uid TEXT NOT NULL,
                    model TEXT,
                    manufacturer TEXT,
                    android_version TEXT,
                    serial TEXT,
                    status TEXT NOT NULL DEFAULT 'added',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (case_id) REFERENCES cases(case_id),
                    UNIQUE (case_id, device_uid)
                )
                """
            )
            self._migrate_devices_unique_constraint(conn)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS custody_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_id INTEGER NOT NULL,
                    device_id INTEGER,
                    event_type TEXT NOT NULL,
                    event_message TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    FOREIGN KEY (case_id) REFERENCES cases(case_id),
                    FOREIGN KEY (device_id) REFERENCES devices(device_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS evidence (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_number TEXT NOT NULL,
                    device_uid TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    path TEXT NOT NULL,
                    size INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    md5 TEXT NOT NULL,
                    created_time TEXT NOT NULL,
                    modified_time TEXT NOT NULL,
                    acquired_time TEXT NOT NULL,
                    file_type TEXT NOT NULL
                )
                """
            )
            self._migrate_evidence_columns(conn)
            self._migrate_evidence_phase3_columns(conn)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS evidence_notes (
                    note_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    evidence_id INTEGER NOT NULL,
                    note_text TEXT NOT NULL,
                    author TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (evidence_id) REFERENCES evidence(id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS evidence_migrations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_number TEXT NOT NULL,
                    device_uid TEXT NOT NULL,
                    migrated_at TEXT NOT NULL,
                    source_path TEXT,
                    records_imported INTEGER NOT NULL DEFAULT 0,
                    UNIQUE (case_number, device_uid)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS acquisitions (
                    acquisition_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_number TEXT NOT NULL,
                    device_uid TEXT NOT NULL,
                    case_id INTEGER,
                    device_id INTEGER,
                    profile TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    completed_at TEXT,
                    files_acquired INTEGER NOT NULL DEFAULT 0,
                    total_size INTEGER NOT NULL DEFAULT 0,
                    verified_count INTEGER NOT NULL DEFAULT 0,
                    mismatched_count INTEGER NOT NULL DEFAULT 0,
                    missing_count INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (case_id) REFERENCES cases(case_id),
                    FOREIGN KEY (device_id) REFERENCES devices(device_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS timeline_events (
                    timeline_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_number TEXT NOT NULL,
                    device_uid TEXT NOT NULL,
                    case_id INTEGER,
                    device_id INTEGER,
                    evidence_id INTEGER,
                    event_timestamp_utc TEXT NOT NULL,
                    event_timestamp_local TEXT,
                    source TEXT NOT NULL,
                    collector_name TEXT,
                    artifact_type TEXT,
                    category TEXT,
                    event_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT,
                    severity TEXT NOT NULL DEFAULT 'Info',
                    source_file TEXT,
                    evidence_reference TEXT,
                    metadata_json TEXT,
                    dedup_key TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (case_id) REFERENCES cases(case_id),
                    FOREIGN KEY (device_id) REFERENCES devices(device_id),
                    FOREIGN KEY (evidence_id) REFERENCES evidence(id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS timeline_sources (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_number TEXT NOT NULL,
                    device_uid TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    last_cursor TEXT,
                    last_built_at TEXT,
                    events_generated INTEGER NOT NULL DEFAULT 0,
                    UNIQUE (case_number, device_uid, source_name)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS timeline_bookmarks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timeline_id INTEGER NOT NULL UNIQUE,
                    note TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (timeline_id) REFERENCES timeline_events(timeline_id)
                )
                """
            )
            self._create_messaging_schema(conn)
            self._create_browser_schema(conn)
            self._migrate_browser_phase72_schema(conn)
            self._create_system_schema(conn)
            self._migrate_system_phase731_schema(conn)
            self._create_trail_schema(conn)
            self._migrate_trail_phase75_schema(conn)
            self._create_indexes(conn)
            conn.commit()
        finally:
            conn.close()

    def _create_messaging_schema(self, conn: sqlite3.Connection) -> None:
        """Phase 5.1: generic, application-agnostic messaging framework tables.

        No table here is named after a specific app (``whatsapp_messages``,
        etc.) -- every future :class:`~core.messaging.parser_base.MessagingParser`
        (WhatsApp, Telegram, Signal, ...) writes into these same nine
        tables through :class:`~core.messaging.engine.MessagingEngine`,
        identified only by the generic ``app_key`` string registered in
        ``messaging_apps``.
        """
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS messaging_apps (
                app_id INTEGER PRIMARY KEY AUTOINCREMENT,
                app_key TEXT NOT NULL UNIQUE,
                display_name TEXT NOT NULL,
                package_name TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS conversations (
                conversation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_number TEXT NOT NULL,
                device_uid TEXT NOT NULL,
                app_key TEXT NOT NULL,
                external_conversation_id TEXT,
                conversation_name TEXT,
                conversation_type TEXT NOT NULL DEFAULT 'private',
                created_time TEXT,
                evidence_id INTEGER,
                metadata_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (evidence_id) REFERENCES evidence(id),
                UNIQUE (case_number, device_uid, app_key, external_conversation_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS participants (
                participant_id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER NOT NULL,
                display_name TEXT,
                phone TEXT,
                username TEXT,
                profile_identifier TEXT,
                metadata_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (conversation_id) REFERENCES conversations(conversation_id),
                UNIQUE (conversation_id, profile_identifier)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS conversation_members (
                member_id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER NOT NULL,
                participant_id INTEGER NOT NULL,
                role TEXT,
                joined_time TEXT,
                left_time TEXT,
                metadata_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (conversation_id) REFERENCES conversations(conversation_id),
                FOREIGN KEY (participant_id) REFERENCES participants(participant_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                message_id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_number TEXT NOT NULL,
                device_uid TEXT NOT NULL,
                conversation_id INTEGER NOT NULL,
                app_key TEXT NOT NULL,
                external_message_id TEXT,
                sender_participant_id INTEGER,
                receiver_participant_id INTEGER,
                timestamp_utc TEXT NOT NULL,
                message_type TEXT NOT NULL DEFAULT 'text',
                body TEXT,
                reply_to_message_id INTEGER,
                forwarded_flag INTEGER NOT NULL DEFAULT 0,
                edited_flag INTEGER NOT NULL DEFAULT 0,
                deleted_flag INTEGER NOT NULL DEFAULT 0,
                recovered_flag INTEGER NOT NULL DEFAULT 0,
                attachment_id INTEGER,
                evidence_id INTEGER,
                metadata_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (conversation_id) REFERENCES conversations(conversation_id),
                FOREIGN KEY (sender_participant_id) REFERENCES participants(participant_id),
                FOREIGN KEY (receiver_participant_id) REFERENCES participants(participant_id),
                FOREIGN KEY (reply_to_message_id) REFERENCES messages(message_id),
                FOREIGN KEY (evidence_id) REFERENCES evidence(id),
                UNIQUE (conversation_id, external_message_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS attachments (
                attachment_id INTEGER PRIMARY KEY AUTOINCREMENT,
                message_id INTEGER,
                evidence_id INTEGER,
                filename TEXT,
                mime_type TEXT,
                size INTEGER,
                hash TEXT,
                thumbnail TEXT,
                metadata_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (message_id) REFERENCES messages(message_id),
                FOREIGN KEY (evidence_id) REFERENCES evidence(id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS message_reactions (
                reaction_id INTEGER PRIMARY KEY AUTOINCREMENT,
                message_id INTEGER NOT NULL,
                participant_id INTEGER,
                reaction TEXT NOT NULL,
                reacted_time TEXT,
                metadata_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (message_id) REFERENCES messages(message_id),
                FOREIGN KEY (participant_id) REFERENCES participants(participant_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS message_calls (
                call_id INTEGER PRIMARY KEY AUTOINCREMENT,
                message_id INTEGER,
                conversation_id INTEGER NOT NULL,
                call_type TEXT,
                call_direction TEXT,
                duration_seconds INTEGER,
                started_time TEXT,
                ended_time TEXT,
                participant_id INTEGER,
                metadata_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (message_id) REFERENCES messages(message_id),
                FOREIGN KEY (conversation_id) REFERENCES conversations(conversation_id),
                FOREIGN KEY (participant_id) REFERENCES participants(participant_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS message_locations (
                location_id INTEGER PRIMARY KEY AUTOINCREMENT,
                message_id INTEGER NOT NULL,
                latitude REAL,
                longitude REAL,
                address TEXT,
                accuracy REAL,
                metadata_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (message_id) REFERENCES messages(message_id)
            )
            """
        )

    def _migrate_evidence_columns(self, conn: sqlite3.Connection) -> None:
        """Add Phase 2 evidence metadata columns to older databases.

        Additive-only (nullable, no default data loss) so existing cases
        and rows created before Phase 2 keep working unchanged.
        """
        existing_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(evidence)").fetchall()
        }
        new_columns = ("category", "source_path", "collector_name", "acquisition_status")
        for column in new_columns:
            if column not in existing_columns:
                conn.execute(f"ALTER TABLE evidence ADD COLUMN {column} TEXT")

    def _migrate_evidence_phase3_columns(self, conn: sqlite3.Connection) -> None:
        """Add Phase 3.1 evidence-database columns to older databases.

        ``case_id``/``device_id`` are nullable FK-style companions to the
        existing string ``case_number``/``device_uid`` columns (kept as-is
        so every existing call site and query continues to work
        unchanged); they are populated on new writes by resolving the
        case/device record at registration time. The three ``*_flag``
        columns default to ``0`` so existing rows read as "not
        bookmarked/deleted/recovered" rather than NULL.
        """
        existing_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(evidence)").fetchall()
        }
        text_columns = (
            "artifact_type",
            "extension",
            "destination_path",
            "accessed_time",
            "mime_type",
            "integrity_status",
        )
        for column in text_columns:
            if column not in existing_columns:
                conn.execute(f"ALTER TABLE evidence ADD COLUMN {column} TEXT")

        int_columns = ("case_id", "device_id")
        for column in int_columns:
            if column not in existing_columns:
                conn.execute(f"ALTER TABLE evidence ADD COLUMN {column} INTEGER")

        flag_columns = ("deleted_flag", "recovered_flag", "bookmark_flag")
        for column in flag_columns:
            if column not in existing_columns:
                conn.execute(f"ALTER TABLE evidence ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0")

    def _create_indexes(self, conn: sqlite3.Connection) -> None:
        """Create lookup indexes for the evidence table's most common query columns.

        ``CREATE INDEX IF NOT EXISTS`` is idempotent, so this can safely
        run on every startup regardless of whether the database is new or
        pre-existing.
        """
        index_definitions = (
            ("idx_evidence_filename", "filename"),
            ("idx_evidence_category", "category"),
            ("idx_evidence_sha256", "sha256"),
            ("idx_evidence_md5", "md5"),
            ("idx_evidence_collector", "collector_name"),
            ("idx_evidence_case_number", "case_number"),
            ("idx_evidence_case_id", "case_id"),
            ("idx_evidence_device_uid", "device_uid"),
            ("idx_evidence_device_id", "device_id"),
            ("idx_evidence_extension", "extension"),
        )
        for index_name, column in index_definitions:
            conn.execute(f"CREATE INDEX IF NOT EXISTS {index_name} ON evidence ({column})")

        conn.execute("CREATE INDEX IF NOT EXISTS idx_evidence_notes_evidence_id ON evidence_notes (evidence_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_acquisitions_case_number ON acquisitions (case_number)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_acquisitions_device_uid ON acquisitions (device_uid)")

        timeline_index_definitions = (
            ("idx_timeline_events_case_number", "case_number"),
            ("idx_timeline_events_device_uid", "device_uid"),
            ("idx_timeline_events_timestamp", "event_timestamp_utc"),
            ("idx_timeline_events_category", "category"),
            ("idx_timeline_events_collector", "collector_name"),
            ("idx_timeline_events_event_type", "event_type"),
            ("idx_timeline_events_evidence_id", "evidence_id"),
        )
        for index_name, column in timeline_index_definitions:
            conn.execute(f"CREATE INDEX IF NOT EXISTS {index_name} ON timeline_events ({column})")

        self._create_messaging_indexes(conn)

    def _create_messaging_indexes(self, conn: sqlite3.Connection) -> None:
        conversations_indexes = (
            ("idx_conversations_case_number", "case_number"),
            ("idx_conversations_device_uid", "device_uid"),
            ("idx_conversations_app_key", "app_key"),
        )
        for index_name, column in conversations_indexes:
            conn.execute(f"CREATE INDEX IF NOT EXISTS {index_name} ON conversations ({column})")

        conn.execute("CREATE INDEX IF NOT EXISTS idx_participants_conversation_id ON participants (conversation_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_participants_phone ON participants (phone)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_participants_username ON participants (username)")

        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_conversation_members_conversation_id ON conversation_members (conversation_id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_conversation_members_participant_id ON conversation_members (participant_id)"
        )

        messages_indexes = (
            ("idx_messages_case_number", "case_number"),
            ("idx_messages_device_uid", "device_uid"),
            ("idx_messages_conversation_id", "conversation_id"),
            ("idx_messages_app_key", "app_key"),
            ("idx_messages_timestamp_utc", "timestamp_utc"),
            ("idx_messages_sender_participant_id", "sender_participant_id"),
            ("idx_messages_evidence_id", "evidence_id"),
            ("idx_messages_message_type", "message_type"),
            ("idx_messages_forwarded_flag", "forwarded_flag"),
            ("idx_messages_edited_flag", "edited_flag"),
            ("idx_messages_reply_to_message_id", "reply_to_message_id"),
        )
        for index_name, column in messages_indexes:
            conn.execute(f"CREATE INDEX IF NOT EXISTS {index_name} ON messages ({column})")

        conn.execute("CREATE INDEX IF NOT EXISTS idx_attachments_message_id ON attachments (message_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_attachments_evidence_id ON attachments (evidence_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_attachments_hash ON attachments (hash)")

        conn.execute("CREATE INDEX IF NOT EXISTS idx_message_reactions_message_id ON message_reactions (message_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_message_calls_conversation_id ON message_calls (conversation_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_message_locations_message_id ON message_locations (message_id)")

        self._create_browser_indexes(conn)

    def _create_browser_schema(self, conn: sqlite3.Connection) -> None:
        """Phase 7.1: generic, browser-agnostic forensic tables."""
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS browser_apps (
                app_id INTEGER PRIMARY KEY AUTOINCREMENT,
                app_key TEXT NOT NULL UNIQUE,
                display_name TEXT NOT NULL,
                package_name TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS browser_profiles (
                profile_id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_number TEXT NOT NULL,
                device_uid TEXT NOT NULL,
                app_key TEXT NOT NULL,
                external_profile_id TEXT NOT NULL,
                profile_name TEXT,
                profile_path TEXT,
                evidence_id INTEGER,
                metadata_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (evidence_id) REFERENCES evidence(id),
                UNIQUE (case_number, device_uid, app_key, external_profile_id)
            )
            """
        )
        artifact_defs = (
            (
                "browser_history",
                "history_id",
                "external_history_id",
                "url TEXT NOT NULL, title TEXT, visit_count INTEGER NOT NULL DEFAULT 0, typed_count INTEGER NOT NULL DEFAULT 0, last_visit_time TEXT",
            ),
            (
                "browser_downloads",
                "download_id",
                "external_download_id",
                "url TEXT, target_path TEXT, start_time TEXT, end_time TEXT, received_bytes INTEGER, total_bytes INTEGER, state TEXT",
            ),
            (
                "browser_bookmarks",
                "bookmark_id",
                "external_bookmark_id",
                "url TEXT, title TEXT, folder TEXT, date_added TEXT",
            ),
            (
                "browser_search_terms",
                "search_id",
                "external_search_id",
                "search_term TEXT NOT NULL, url TEXT, search_time TEXT",
            ),
            (
                "browser_cookies",
                "cookie_id",
                "external_cookie_id",
                "host TEXT, name TEXT, path TEXT, created_time TEXT, expires_time TEXT, secure_flag INTEGER NOT NULL DEFAULT 0, http_only_flag INTEGER NOT NULL DEFAULT 0",
            ),
            (
                "browser_sessions",
                "session_id",
                "external_session_id",
                "session_type TEXT, started_time TEXT, ended_time TEXT, tab_count INTEGER NOT NULL DEFAULT 0",
            ),
            (
                "browser_autofill",
                "autofill_id",
                "external_autofill_id",
                "field_name TEXT, created_time TEXT, last_used_time TEXT, use_count INTEGER NOT NULL DEFAULT 0",
            ),
            (
                "browser_extensions",
                "extension_id",
                "external_extension_id",
                "name TEXT, version TEXT, enabled_flag INTEGER NOT NULL DEFAULT 1",
            ),
            (
                "browser_tabs",
                "tab_id",
                "external_tab_id",
                "url TEXT, title TEXT, last_accessed TEXT",
            ),
            (
                "browser_cache_index",
                "cache_id",
                "external_cache_id",
                "url TEXT, cache_key TEXT, last_updated TEXT",
            ),
            (
                "browser_favicons",
                "favicon_id",
                "external_favicon_id",
                "url TEXT, icon_url TEXT, last_updated TEXT",
            ),
            (
                "browser_unknown_artifacts",
                "unknown_id",
                "external_artifact_id",
                "artifact_type TEXT NOT NULL DEFAULT 'unknown', description TEXT",
            ),
        )
        for table, pk, external_id, columns in artifact_defs:
            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {table} (
                    {pk} INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_number TEXT NOT NULL,
                    device_uid TEXT NOT NULL,
                    app_key TEXT NOT NULL,
                    profile_id INTEGER NOT NULL,
                    {external_id} TEXT NOT NULL,
                    {columns},
                    evidence_id INTEGER,
                    metadata_json TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (profile_id) REFERENCES browser_profiles(profile_id),
                    FOREIGN KEY (evidence_id) REFERENCES evidence(id),
                    UNIQUE (case_number, device_uid, app_key, profile_id, {external_id})
                )
                """
            )
        phase72_defs = (
            (
                "browser_domains",
                "domain_id",
                "external_domain_id",
                "domain TEXT NOT NULL, visit_count INTEGER NOT NULL DEFAULT 0, typed_count INTEGER NOT NULL DEFAULT 0, last_visit_time TEXT",
            ),
            (
                "browser_navigation",
                "navigation_id",
                "external_navigation_id",
                "url TEXT NOT NULL, title TEXT, visit_time TEXT, transition TEXT, from_visit_id INTEGER, redirect_chain TEXT",
            ),
            (
                "browser_top_sites",
                "top_site_id",
                "external_top_site_id",
                "url TEXT NOT NULL, title TEXT, url_rank INTEGER, last_updated TEXT",
            ),
            (
                "browser_permissions",
                "permission_id",
                "external_permission_id",
                "permission_type TEXT NOT NULL, origin TEXT, setting TEXT, last_updated TEXT",
            ),
            (
                "browser_storage_metadata",
                "storage_id",
                "external_storage_id",
                "storage_type TEXT NOT NULL, origin TEXT, name TEXT, last_updated TEXT",
            ),
        )
        for table, pk, external_id, columns in phase72_defs:
            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {table} (
                    {pk} INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_number TEXT NOT NULL,
                    device_uid TEXT NOT NULL,
                    app_key TEXT NOT NULL,
                    profile_id INTEGER NOT NULL,
                    {external_id} TEXT NOT NULL,
                    {columns},
                    evidence_id INTEGER,
                    metadata_json TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (profile_id) REFERENCES browser_profiles(profile_id),
                    FOREIGN KEY (evidence_id) REFERENCES evidence(id),
                    UNIQUE (case_number, device_uid, app_key, profile_id, {external_id})
                )
                """
            )

    def _migrate_browser_phase72_schema(self, conn: sqlite3.Connection) -> None:
        """Additive Phase 7.2 browser tables for existing databases."""
        existing = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "browser_domains" in existing:
            return
        phase72_defs = (
            (
                "browser_domains",
                "domain_id",
                "external_domain_id",
                "domain TEXT NOT NULL, visit_count INTEGER NOT NULL DEFAULT 0, typed_count INTEGER NOT NULL DEFAULT 0, last_visit_time TEXT",
            ),
            (
                "browser_navigation",
                "navigation_id",
                "external_navigation_id",
                "url TEXT NOT NULL, title TEXT, visit_time TEXT, transition TEXT, from_visit_id INTEGER, redirect_chain TEXT",
            ),
            (
                "browser_top_sites",
                "top_site_id",
                "external_top_site_id",
                "url TEXT NOT NULL, title TEXT, url_rank INTEGER, last_updated TEXT",
            ),
            (
                "browser_permissions",
                "permission_id",
                "external_permission_id",
                "permission_type TEXT NOT NULL, origin TEXT, setting TEXT, last_updated TEXT",
            ),
            (
                "browser_storage_metadata",
                "storage_id",
                "external_storage_id",
                "storage_type TEXT NOT NULL, origin TEXT, name TEXT, last_updated TEXT",
            ),
        )
        for table, pk, external_id, columns in phase72_defs:
            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {table} (
                    {pk} INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_number TEXT NOT NULL,
                    device_uid TEXT NOT NULL,
                    app_key TEXT NOT NULL,
                    profile_id INTEGER NOT NULL,
                    {external_id} TEXT NOT NULL,
                    {columns},
                    evidence_id INTEGER,
                    metadata_json TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (profile_id) REFERENCES browser_profiles(profile_id),
                    FOREIGN KEY (evidence_id) REFERENCES evidence(id),
                    UNIQUE (case_number, device_uid, app_key, profile_id, {external_id})
                )
                """
            )

    def _create_browser_indexes(self, conn: sqlite3.Connection) -> None:
        profile_indexes = (
            ("idx_browser_profiles_case_number", "case_number"),
            ("idx_browser_profiles_device_uid", "device_uid"),
            ("idx_browser_profiles_app_key", "app_key"),
        )
        for index_name, column in profile_indexes:
            conn.execute(f"CREATE INDEX IF NOT EXISTS {index_name} ON browser_profiles ({column})")

        for table in (
            "browser_history",
            "browser_downloads",
            "browser_bookmarks",
            "browser_search_terms",
            "browser_cookies",
            "browser_sessions",
        ):
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_case_number ON {table} (case_number)")
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_device_uid ON {table} (device_uid)")
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_app_key ON {table} (app_key)")
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_profile_id ON {table} (profile_id)")
            if table == "browser_history":
                conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_last_visit_time ON {table} (last_visit_time)")
            if table == "browser_search_terms":
                conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_search_term ON {table} (search_term)")

        for table, column in (
            ("browser_domains", "domain"),
            ("browser_navigation", "visit_time"),
            ("browser_top_sites", "url_rank"),
            ("browser_permissions", "origin"),
            ("browser_storage_metadata", "storage_type"),
            ("browser_extensions", "name"),
            ("browser_cookies", "host"),
        ):
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_case_number ON {table} (case_number)")
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_device_uid ON {table} (device_uid)")
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_app_key ON {table} (app_key)")
            if column:
                conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_{column} ON {table} ({column})")

        self._create_system_indexes(conn)

    def _create_system_schema(self, conn: sqlite3.Connection) -> None:
        """Phase 7.3.1: System Artifact Framework foundation tables.

        Framework-only: no parser populates these tables yet. Every future
        :class:`~core.system.parser_base.SystemParser` (Applications, Wi-Fi,
        Bluetooth, Downloads, Device Information, Media, SIM, Accounts, ...)
        writes into these same generic tables through
        :class:`~core.system.engine.SystemEngine`, identified only by the
        ``source_key`` string registered on ``system_sources``.
        """
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS system_sources (
                source_id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_number TEXT NOT NULL,
                device_uid TEXT NOT NULL,
                source_key TEXT NOT NULL,
                external_source_id TEXT NOT NULL,
                source_name TEXT,
                source_path TEXT,
                evidence_id INTEGER,
                metadata_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (evidence_id) REFERENCES evidence(id),
                UNIQUE (case_number, device_uid, source_key, external_source_id)
            )
            """
        )
        artifact_defs = (
            (
                "installed_applications",
                "application_id",
                "external_application_id",
                "package_name TEXT NOT NULL, app_label TEXT, version_name TEXT, install_time TEXT, update_time TEXT, removed_flag INTEGER NOT NULL DEFAULT 0",
            ),
            (
                "application_permissions",
                "permission_id",
                "external_permission_id",
                "package_name TEXT NOT NULL, permission_name TEXT NOT NULL, granted_flag INTEGER NOT NULL DEFAULT 1",
            ),
            (
                "device_information",
                "device_info_id",
                "external_device_info_id",
                "info_key TEXT NOT NULL, info_value TEXT, captured_time TEXT",
            ),
            (
                "storage_information",
                "storage_id",
                "external_storage_id",
                "volume_label TEXT, mount_path TEXT, total_bytes INTEGER, free_bytes INTEGER",
            ),
            (
                "wifi_networks",
                "wifi_id",
                "external_wifi_id",
                "ssid TEXT NOT NULL, security_type TEXT, last_connected TEXT",
            ),
            (
                "bluetooth_devices",
                "bluetooth_id",
                "external_bluetooth_id",
                "device_name TEXT, device_address TEXT, last_connected TEXT",
            ),
            (
                "accounts",
                "account_id",
                "external_account_id",
                "account_type TEXT, account_name TEXT, sync_enabled INTEGER",
            ),
            (
                "sim_information",
                "sim_id",
                "external_sim_id",
                "carrier_name TEXT, sim_serial TEXT, phone_number TEXT, sim_state TEXT",
            ),
            (
                "downloads_metadata",
                "download_id",
                "external_download_id",
                "file_name TEXT NOT NULL, file_path TEXT, file_size INTEGER, modified_time TEXT, source_url TEXT",
            ),
            (
                "recent_documents",
                "document_id",
                "external_document_id",
                "file_name TEXT NOT NULL, file_path TEXT, file_size INTEGER, created_time TEXT, modified_time TEXT",
            ),
            (
                "media_metadata",
                "media_id",
                "external_media_id",
                "file_name TEXT NOT NULL, file_path TEXT, media_type TEXT, file_size INTEGER, created_time TEXT, modified_time TEXT",
            ),
            (
                "system_events",
                "system_event_id",
                "external_event_id",
                "event_type TEXT NOT NULL, title TEXT, description TEXT, event_time TEXT, dedup_key TEXT",
            ),
        )
        for table, pk, external_id, columns in artifact_defs:
            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {table} (
                    {pk} INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_number TEXT NOT NULL,
                    device_uid TEXT NOT NULL,
                    source_key TEXT NOT NULL,
                    source_id INTEGER NOT NULL,
                    {external_id} TEXT NOT NULL,
                    {columns},
                    evidence_id INTEGER,
                    metadata_json TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (source_id) REFERENCES system_sources(source_id),
                    FOREIGN KEY (evidence_id) REFERENCES evidence(id),
                    UNIQUE (case_number, device_uid, source_key, source_id, {external_id})
                )
                """
            )

    def _migrate_system_phase731_schema(self, conn: sqlite3.Connection) -> None:
        """Additive Phase 7.3.1 system framework tables for existing databases."""
        existing = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "system_sources" in existing:
            return
        self._create_system_schema(conn)

    def _create_system_indexes(self, conn: sqlite3.Connection) -> None:
        for index_name, column in (
            ("idx_system_sources_case_number", "case_number"),
            ("idx_system_sources_device_uid", "device_uid"),
            ("idx_system_sources_source_key", "source_key"),
        ):
            conn.execute(f"CREATE INDEX IF NOT EXISTS {index_name} ON system_sources ({column})")

        for table, extra_column in (
            ("installed_applications", "package_name"),
            ("application_permissions", "permission_name"),
            ("device_information", "info_key"),
            ("storage_information", "mount_path"),
            ("wifi_networks", "ssid"),
            ("bluetooth_devices", "device_name"),
            ("accounts", "account_name"),
            ("sim_information", "sim_serial"),
            ("downloads_metadata", "file_name"),
            ("recent_documents", "file_name"),
            ("media_metadata", "file_name"),
            ("system_events", "event_type"),
        ):
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_case_number ON {table} (case_number)")
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_device_uid ON {table} (device_uid)")
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_source_key ON {table} (source_key)")
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_source_id ON {table} (source_id)")
            if extra_column:
                conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_{extra_column} ON {table} ({extra_column})")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_system_events_dedup_key ON system_events (dedup_key)")

    def _create_trail_schema(self, conn: sqlite3.Connection) -> None:
        """Phase 7.5: forensic trail reconstruction tables."""
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS forensic_trails (
                trail_id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_number TEXT NOT NULL,
                device_uid TEXT NOT NULL,
                trail_type TEXT NOT NULL,
                external_trail_id TEXT NOT NULL,
                start_time TEXT,
                end_time TEXT,
                primary_application TEXT,
                related_applications TEXT,
                confidence_score REAL NOT NULL DEFAULT 0.0,
                evidence_count INTEGER NOT NULL DEFAULT 0,
                metadata_json TEXT,
                created_at TEXT NOT NULL,
                UNIQUE (case_number, device_uid, external_trail_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS trail_steps (
                step_id INTEGER PRIMARY KEY AUTOINCREMENT,
                trail_id INTEGER NOT NULL,
                step_order INTEGER NOT NULL,
                step_type TEXT NOT NULL,
                step_time TEXT,
                title TEXT,
                description TEXT,
                source_domain TEXT,
                evidence_id INTEGER,
                timeline_id INTEGER,
                artifact_ref TEXT,
                metadata_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (trail_id) REFERENCES forensic_trails(trail_id),
                FOREIGN KEY (evidence_id) REFERENCES evidence(id),
                FOREIGN KEY (timeline_id) REFERENCES timeline_events(timeline_id),
                UNIQUE (trail_id, step_order)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS trail_artifact_links (
                link_id INTEGER PRIMARY KEY AUTOINCREMENT,
                trail_id INTEGER NOT NULL,
                evidence_id INTEGER,
                timeline_id INTEGER,
                artifact_domain TEXT,
                artifact_type TEXT,
                artifact_id INTEGER,
                correlation_type TEXT,
                metadata_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (trail_id) REFERENCES forensic_trails(trail_id),
                FOREIGN KEY (evidence_id) REFERENCES evidence(id),
                FOREIGN KEY (timeline_id) REFERENCES timeline_events(timeline_id)
            )
            """
        )
        self._create_trail_indexes(conn)

    def _migrate_trail_phase75_schema(self, conn: sqlite3.Connection) -> None:
        """Additive Phase 7.5 trail tables for existing databases."""
        existing = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "forensic_trails" in existing:
            return
        self._create_trail_schema(conn)

    def _create_trail_indexes(self, conn: sqlite3.Connection) -> None:
        conn.execute("CREATE INDEX IF NOT EXISTS idx_forensic_trails_case_number ON forensic_trails (case_number)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_forensic_trails_device_uid ON forensic_trails (device_uid)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_forensic_trails_trail_type ON forensic_trails (trail_type)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_forensic_trails_start_time ON forensic_trails (start_time)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_forensic_trails_confidence_score ON forensic_trails (confidence_score)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_forensic_trails_primary_application ON forensic_trails (primary_application)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_trail_steps_trail_id ON trail_steps (trail_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_trail_steps_step_type ON trail_steps (step_type)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_trail_steps_timeline_id ON trail_steps (timeline_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_trail_steps_evidence_id ON trail_steps (evidence_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_trail_artifact_links_trail_id ON trail_artifact_links (trail_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_trail_artifact_links_evidence_id ON trail_artifact_links (evidence_id)")

    def _migrate_devices_unique_constraint(self, conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'devices'"
        ).fetchone()
        if row is None:
            return

        table_sql = row["sql"] or ""
        has_global_device_unique = "device_uid TEXT UNIQUE NOT NULL" in table_sql
        has_case_device_unique = "UNIQUE (case_id, device_uid)" in table_sql
        if not has_global_device_unique or has_case_device_unique:
            return

        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("ALTER TABLE devices RENAME TO devices_old")
        conn.execute(
            """
            CREATE TABLE devices (
                device_id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id INTEGER NOT NULL,
                device_uid TEXT NOT NULL,
                model TEXT,
                manufacturer TEXT,
                android_version TEXT,
                serial TEXT,
                status TEXT NOT NULL DEFAULT 'added',
                created_at TEXT NOT NULL,
                FOREIGN KEY (case_id) REFERENCES cases(case_id),
                UNIQUE (case_id, device_uid)
            )
            """
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO devices (
                device_id, case_id, device_uid, model, manufacturer, android_version, serial, status, created_at
            )
            SELECT device_id, case_id, device_uid, model, manufacturer, android_version, serial, status, created_at
            FROM devices_old
            """
        )
        conn.execute("DROP TABLE devices_old")
        conn.execute("PRAGMA foreign_keys = ON")


mft_db = MFTDatabase()


def resolve_db_path(db_path: Optional[str | MFTDatabase] = None) -> Optional[str]:
    """Normalize repository ``db_path`` arguments to a filesystem path string."""
    if db_path is None:
        return None
    if isinstance(db_path, MFTDatabase):
        return str(db_path.db_path)
    return str(db_path)


def get_db() -> MFTDatabase:
    return mft_db
