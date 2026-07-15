"""Tests for case device UID resolution."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ui.device_resolver import discover_device_uids, resolve_device_uid


class DeviceResolverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.case_number = "111333333"
        self.device_uid = "ZA223HP4B6"
        self.device_root = self.tmp / "cases" / self.case_number / "devices" / self.device_uid
        self.device_root.mkdir(parents=True)

    @patch("ui.device_resolver.case_manager")
    @patch("ui.device_resolver.load_case", return_value=None)
    @patch("ui.device_resolver.EvidenceRepository")
    def test_discover_device_uids_from_disk(self, mock_repo, _mock_case, mock_case_manager) -> None:
        mock_case_manager.cases_root = self.tmp / "cases"
        mock_repo.return_value.list_distinct_device_uids.return_value = []

        uids = discover_device_uids(self.case_number)
        self.assertEqual(uids, [self.device_uid])

    @patch("ui.device_resolver.case_manager")
    @patch("ui.device_resolver.load_case", return_value=None)
    @patch("ui.device_resolver.EvidenceRepository")
    def test_resolve_device_uid_when_disconnected(self, mock_repo, _mock_case, mock_case_manager) -> None:
        mock_case_manager.cases_root = self.tmp / "cases"
        mock_repo.return_value.list_distinct_device_uids.return_value = []

        resolved = resolve_device_uid(self.case_number, None)
        self.assertEqual(resolved, self.device_uid)


if __name__ == "__main__":
    unittest.main()
