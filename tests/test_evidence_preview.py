"""Tests for evidence preview path resolution and kind detection."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ui.evidence_viewer.query_builder import preview_kind_for_record, resolve_evidence_file_path


class EvidencePreviewPathTests(unittest.TestCase):
    def test_resolve_absolute_path(self) -> None:
        with mock.patch("pathlib.Path.is_file", return_value=True):
            record = {"path": r"C:\case\evidence\photo.jpg"}
            resolved = resolve_evidence_file_path(record)
            self.assertEqual(resolved, Path(r"C:\case\evidence\photo.jpg"))

    def test_resolve_relative_with_device_root(self) -> None:
        device_root = Path("/device")
        relative = Path("evidence/images/sample.jpg")
        absolute = device_root / relative

        def fake_is_file(self: Path) -> bool:
            return self == absolute

        with mock.patch.object(Path, "is_file", fake_is_file):
            record = {"path": str(relative)}
            resolved = resolve_evidence_file_path(record, device_root=device_root)
            self.assertEqual(resolved, absolute)

    def test_preview_kind_from_mime(self) -> None:
        record = {"mime_type": "image/jpeg", "path": "photo.bin"}
        kind = preview_kind_for_record(record, Path("photo.bin"))
        self.assertEqual(kind, "image")

    def test_preview_kind_from_extension(self) -> None:
        record = {"mime_type": "", "path": "clip.mp4"}
        kind = preview_kind_for_record(record, Path("clip.mp4"))
        self.assertEqual(kind, "video")

    def test_preview_kind_sniffs_jpeg_header(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            image_path = Path(tmp) / "orphan.dat"
            image_path.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 12)
            record = {"mime_type": "", "path": str(image_path)}
            kind = preview_kind_for_record(record, image_path)
            self.assertEqual(kind, "image")


if __name__ == "__main__":
    unittest.main()
