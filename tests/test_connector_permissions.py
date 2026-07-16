"""Tests for connector permission checks."""

from __future__ import annotations

import unittest

from core.connector.permissions import (
    _parse_granted_permissions,
    check_connector_permissions,
    format_connector_permission_status,
)


class ConnectorPermissionsTests(unittest.TestCase):
    def test_parse_runtime_permissions(self) -> None:
        sample = """
Package [com.mftpro.forensic.connector] (abc):
    requested permissions:
      android.permission.READ_CONTACTS
    install permissions:
    runtime permissions:
      android.permission.READ_CONTACTS: granted=true
      android.permission.READ_SMS: granted=false
      android.permission.READ_CALL_LOG: granted=true
    User 0:
"""
        granted = _parse_granted_permissions(sample)
        self.assertTrue(granted["android.permission.READ_CONTACTS"])
        self.assertFalse(granted["android.permission.READ_SMS"])
        self.assertTrue(granted["android.permission.READ_CALL_LOG"])

    def test_check_connector_permissions_reports_missing(self) -> None:
        dumpsys = """
Package [com.mftpro.forensic.connector] (abc):
    runtime permissions:
      android.permission.READ_CONTACTS: granted=true
      android.permission.READ_SMS: granted=false
"""
        def run_adb(args, timeout=10):
            if args[:3] == ["shell", "getprop", "ro.build.version.sdk"]:
                return "34"
            if args[:3] == ["shell", "dumpsys", "package"]:
                return dumpsys
            raise AssertionError(args)

        result = check_connector_permissions(run_adb)
        self.assertEqual(result["status"], "ok")
        self.assertFalse(result["all_granted"])
        self.assertIn("android.permission.READ_SMS", result["missing"])
        text = format_connector_permission_status(result)
        self.assertIn("SMS", text)

    def test_format_all_granted(self) -> None:
        text = format_connector_permission_status({"status": "ok", "all_granted": True})
        self.assertIn("all granted", text.lower())


if __name__ == "__main__":
    unittest.main()
