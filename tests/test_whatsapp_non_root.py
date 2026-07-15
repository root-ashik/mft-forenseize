"""Tests for non-root WhatsApp chat acquisition guidance."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from core.acquisition.capability_messaging import evaluate_messaging_app
from core.android.android_profile import AndroidProfile
from core.messaging import whatsapp_config
from core.messaging.whatsapp_non_root import WHATSAPP_NON_ROOT_CHAT_STEPS


class _FakePackage:
    package_name = "com.whatsapp"
    app_key = "whatsapp"
    display_name = "WhatsApp"
    media_folder_name = "WhatsApp"


def _non_root_profile() -> AndroidProfile:
    return AndroidProfile(
        android_version="14",
        sdk=34,
        manufacturer="Motorola",
        brand="motorola",
        model="Edge 40",
        root_state="NOT_ROOTED",
        scoped_storage=True,
        adb_capabilities={"packages": True},
    )


class WhatsAppNonRootGuidanceTests(unittest.TestCase):
    def test_whatsapp_includes_non_root_steps_when_not_rooted(self) -> None:
        run_adb = MagicMock(return_value="versionName=2.24.1")
        result = evaluate_messaging_app(
            run_adb,
            app_key="whatsapp",
            package_module=whatsapp_config,
            package=_FakePackage(),
            installed_packages={"com.whatsapp"},
            storage_root="/storage/emulated/0",
            android_profile=_non_root_profile(),
            storage_layout=None,
            timeout=5,
            path_probe=None,
        )
        self.assertEqual(result["non_root_chat_steps"], list(WHATSAPP_NON_ROOT_CHAT_STEPS))
        self.assertIn("sandbox_chat_db_requires_backup_or_export", result["restrictions"])
        self.assertNotIn("sandbox_paths_blocked_without_root", result["restrictions"])

    def test_other_apps_do_not_include_whatsapp_steps(self) -> None:
        from core.messaging import telegram_config

        class _TelegramPackage:
            package_name = "org.telegram.messenger"
            app_key = "telegram"
            display_name = "Telegram"
            media_folder_name = "Telegram"

        run_adb = MagicMock(return_value="versionName=10.0")
        result = evaluate_messaging_app(
            run_adb,
            app_key="telegram",
            package_module=telegram_config,
            package=_TelegramPackage(),
            installed_packages={"org.telegram.messenger"},
            storage_root="/storage/emulated/0",
            android_profile=_non_root_profile(),
            storage_layout=None,
            timeout=5,
            path_probe=None,
        )
        self.assertNotIn("non_root_chat_steps", result)


if __name__ == "__main__":
    unittest.main()
