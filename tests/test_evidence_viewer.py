import unittest

from ui.evidence_viewer import filter_evidence_records


class EvidenceViewerTests(unittest.TestCase):
    def test_filter_evidence_records_matches_filename_path_and_hash(self) -> None:
        records = [
            {
                "filename": "photo.jpg",
                "path": "/case/device/media/photo.jpg",
                "sha256": "abc123",
                "size": 100,
                "file_type": "jpg",
            },
            {
                "filename": "notes.txt",
                "path": "/case/device/documents/notes.txt",
                "sha256": "def456",
                "size": 200,
                "file_type": "txt",
            },
        ]

        filtered = filter_evidence_records(records, "photo")
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["filename"], "photo.jpg")

        filtered = filter_evidence_records(records, "def456")
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["filename"], "notes.txt")


if __name__ == "__main__":
    unittest.main()
