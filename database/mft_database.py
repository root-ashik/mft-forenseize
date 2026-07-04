import sqlite3
from pathlib import Path
from typing import Optional


class MFTDatabase:
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = Path(db_path) if db_path else Path(__file__).resolve().parent.parent / "database" / "mft_evidence.db"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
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
            conn.commit()
        finally:
            conn.close()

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


def get_db() -> MFTDatabase:
    return mft_db
