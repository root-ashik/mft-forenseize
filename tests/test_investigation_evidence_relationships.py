"""Phase 7.4: EvidenceRelationshipEngine tests.

Covers ``related_artifacts()`` finding hits across Messaging/Browser/System/
Timeline for one ``evidence_id``, and ``duplicate_files()`` correctly
grouping (and excluding singletons from) evidence rows by ``sha256``.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.investigation.evidence_relationships import EvidenceRelationshipEngine
from core.system.models import MediaArtifact
from database.mft_database import MFTDatabase
from database.repositories.browser_artifact_repository import BrowserArtifactRepository
from database.repositories.conversation_repository import ConversationRepository
from database.repositories.evidence_repository import EvidenceRepository
from database.repositories.media_repository import MediaRepository
from database.repositories.message_repository import MessageRepository
from database.repositories.system_source_repository import SystemRepository
from database.repositories.timeline_repository import TimelineRepository


def _evidence_fields(case_number: str, device_uid: str, filename: str, sha256: str, size: int = 100) -> dict:
    return {
        "case_number": case_number,
        "device_uid": device_uid,
        "filename": filename,
        "path": f"/sdcard/{filename}",
        "category": "document",
        "sha256": sha256,
        "md5": "m" * 32,
        "size": size,
        "created_time": "2024-01-01 08:00:00",
        "modified_time": "2024-01-01 08:00:00",
        "acquired_time": "2024-01-01 08:00:00",
        "file_type": "document",
    }


class EvidenceRelationshipEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "investigation_evidence.db")
        MFTDatabase(self.db_path)
        self.case_number = "CASE-INV-EVID"
        self.device_uid = "DEV-INV-EVID"
        self.engine = EvidenceRelationshipEngine(self.db_path)

    def test_related_artifacts_finds_hits_across_messaging_browser_system_and_timeline(self) -> None:
        evidence = EvidenceRepository(self.db_path).insert(
            _evidence_fields(self.case_number, self.device_uid, "shared.jpg", "a" * 64)
        )
        evidence_id = evidence["id"]

        conversation = ConversationRepository(self.db_path).insert(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "app_key": "whatsapp",
                "external_conversation_id": "conv-1",
            }
        )
        MessageRepository(self.db_path).insert(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "conversation_id": conversation["conversation_id"],
                "app_key": "whatsapp",
                "external_message_id": "msg-1",
                "timestamp_utc": "2024-01-01 09:00:00",
                "message_type": "image",
                "body": None,
                "evidence_id": evidence_id,
            }
        )

        BrowserArtifactRepository(self.db_path).upsert_download(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "app_key": "chrome",
                "profile_id": 1,
                "external_download_id": "dl-1",
                "url": "https://example.com/shared.jpg",
                "target_path": "/sdcard/shared.jpg",
                "start_time": "2024-01-01 07:00:00",
                "end_time": "2024-01-01 07:00:05",
                "received_bytes": 100,
                "total_bytes": 100,
                "state": "COMPLETE",
                "evidence_id": evidence_id,
                "metadata_json": None,
                "created_at": "2024-01-01 07:00:00",
            }
        )

        source_row = SystemRepository(self.db_path).insert(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "source_key": "android_system",
                "external_source_id": f"android-system-{self.device_uid}",
                "source_name": "Android Device System Artifacts",
                "created_at": "2024-01-01 00:00:00",
            }
        )
        MediaRepository(self.db_path).upsert(
            MediaArtifact(
                external_media_id="media-1",
                file_name="shared.jpg",
                media_type="image",
                evidence_id=evidence_id,
            ).to_fields(
                case_number=self.case_number,
                device_uid=self.device_uid,
                source_key="android_system",
                source_id=source_row["source_id"],
            )
        )

        TimelineRepository(self.db_path).insert_event(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "evidence_id": evidence_id,
                "event_timestamp_utc": "2024-01-01 10:00:00",
                "source": "acquisition",
                "event_type": "evidence_acquired",
                "title": "Evidence acquired: shared.jpg",
                "dedup_key": "acquisition:shared.jpg",
                "created_at": "2024-01-01 10:00:00",
            }
        )

        related = self.engine.related_artifacts(evidence_id, self.case_number, self.device_uid)
        domains_seen = {artifact.domain for artifact in related}
        self.assertEqual(domains_seen, {"messaging", "browser", "system", "timeline"})

    def test_related_artifacts_for_unreferenced_evidence_is_empty(self) -> None:
        evidence = EvidenceRepository(self.db_path).insert(
            _evidence_fields(self.case_number, self.device_uid, "lonely.jpg", "b" * 64)
        )
        related = self.engine.related_artifacts(evidence["id"], self.case_number, self.device_uid)
        self.assertEqual(related, [])

    def test_duplicate_files_groups_rows_sharing_the_same_hash(self) -> None:
        shared_hash = "c" * 64
        EvidenceRepository(self.db_path).insert(_evidence_fields(self.case_number, self.device_uid, "copy1.jpg", shared_hash))
        EvidenceRepository(self.db_path).insert(_evidence_fields(self.case_number, self.device_uid, "copy2.jpg", shared_hash))
        EvidenceRepository(self.db_path).insert(_evidence_fields(self.case_number, self.device_uid, "unique.jpg", "d" * 64))

        groups = self.engine.duplicate_files(self.case_number, self.device_uid)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0].sha256, shared_hash)
        self.assertEqual(groups[0].count, 2)
        self.assertEqual(len(groups[0].evidence_ids), 2)
        self.assertEqual(groups[0].total_size, 200)

    def test_singleton_hashes_are_excluded_from_duplicate_groups(self) -> None:
        EvidenceRepository(self.db_path).insert(_evidence_fields(self.case_number, self.device_uid, "only.jpg", "e" * 64))
        groups = self.engine.duplicate_files(self.case_number, self.device_uid)
        self.assertEqual(groups, [])

    def test_empty_case_yields_no_duplicate_groups(self) -> None:
        self.assertEqual(self.engine.duplicate_files("NO-SUCH-CASE"), [])


if __name__ == "__main__":
    unittest.main()
