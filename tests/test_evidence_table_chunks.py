"""Tests for Evidence Viewer table chunk loading."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from PySide6.QtWidgets import QApplication

from ui.evidence_viewer.evidence_table import EvidenceTableModel
from ui.evidence_viewer.thumbnail_cache import ThumbnailCache


_APP = QApplication.instance() or QApplication([])


class EvidenceTableChunkTests(unittest.TestCase):
    def test_chunk_load_populates_rows_on_main_thread(self) -> None:
        repository = MagicMock()
        repository.find_many_by_ids.return_value = {
            101: {"id": 101, "filename": "photo.jpg", "path": "evidence/photo.jpg", "size": 100},
            102: {"id": 102, "filename": "clip.mp4", "path": "evidence/clip.mp4", "size": 200},
        }
        cache = ThumbnailCache(cache_root=MagicMock())
        model = EvidenceTableModel(repository, cache)
        model.set_evidence_ids([101, 102])

        _APP.processEvents()

        self.assertEqual(model.record_at(0).get("filename"), "photo.jpg")
        self.assertEqual(model.record_at(1).get("filename"), "clip.mp4")


if __name__ == "__main__":
    unittest.main()
