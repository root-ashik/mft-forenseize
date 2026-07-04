import unittest

from ui.evidence_viewer import detect_file_kind, format_json_text


class EvidenceViewerEnhancementTests(unittest.TestCase):
    def test_detect_file_kind_for_common_formats(self) -> None:
        self.assertEqual(detect_file_kind("photo.jpg"), "Image")
        self.assertEqual(detect_file_kind("clip.mp4"), "Video")
        self.assertEqual(detect_file_kind("notes.txt"), "Text")
        self.assertEqual(detect_file_kind("data.db"), "Database")
        self.assertEqual(detect_file_kind("app.apk"), "Application")

    def test_format_json_text_pretty_prints_json(self) -> None:
        payload = '{"a": 1, "b": [2, 3]}'
        formatted = format_json_text(payload)
        self.assertIn('"a": 1', formatted)
        self.assertIn('"b": [', formatted)


if __name__ == "__main__":
    unittest.main()
