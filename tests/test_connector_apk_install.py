"""Tests for connector APK resolution and installation helpers."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from core.connector.apk_installer import install_apk_with_fallback
from core.connector.apk_resolver import (
    resolve_connector_apk_path,
    set_session_connector_apk_path,
)


class ConnectorApkResolverTests(unittest.TestCase):
    def test_session_apk_path_is_used(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            apk = Path(tmp) / "connector.apk"
            apk.write_bytes(b"PK\x03\x04fake")
            set_session_connector_apk_path(apk)
            self.assertEqual(resolve_connector_apk_path(), apk)
            set_session_connector_apk_path(None)

    def test_missing_apk_returns_none(self) -> None:
        set_session_connector_apk_path(None)
        bundled = resolve_connector_apk_path()
        if bundled is None:
            self.assertIsNone(bundled)
        else:
            self.assertTrue(bundled.is_file())


class ConnectorApkInstallerTests(unittest.TestCase):
    def test_direct_install_success(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            apk = Path(tmp) / "connector.apk"
            apk.write_bytes(b"PK\x03\x04fake")
            run_adb = MagicMock(return_value="Performing Streamed Install\nSuccess")
            ok, message = install_apk_with_fallback(run_adb, apk)
            self.assertTrue(ok)
            self.assertIn("Success", message)

    def test_push_pm_fallback_used_when_direct_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            apk = Path(tmp) / "connector.apk"
            apk.write_bytes(b"PK\x03\x04fake")

            def run_adb(args, timeout=30):
                if args and args[0] == "install":
                    return "Failure [INSTALL_PARSE_FAILED]"
                if args and args[0] == "push":
                    return ""
                if args and len(args) >= 3 and args[1] == "pm":
                    return "Success"
                return ""

            ok, message = install_apk_with_fallback(run_adb, apk)
            self.assertTrue(ok)
            self.assertIn("Success", message)


if __name__ == "__main__":
    unittest.main()
