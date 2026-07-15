"""Regression tests for Phase 10.1 artifact_targets API compatibility."""

from __future__ import annotations

import unittest

from core.android.android_profile import AndroidProfile
from core.android.manufacturer_profiles import resolve_manufacturer_profile
from core.android.path_providers import (
    BrowserPathProvider,
    SignalPathProvider,
    TelegramPathProvider,
    WhatsAppPathProvider,
)
from core.android.storage_profiles import StorageLayout
from core.messaging import instagram_config, messenger_config, signal_config, telegram_config, whatsapp_config


def _profile_and_layout() -> tuple[AndroidProfile, StorageLayout]:
    profile = AndroidProfile(manufacturer="motorola", brand="motorola", sdk=33)
    layout = StorageLayout(primary_root="/storage/emulated/0")
    return profile, layout


class MessagingArtifactTargetsApiTests(unittest.TestCase):
    """Every messaging artifact_targets must accept legacy and Phase 10.1 call styles."""

    MODULES = (
        ("whatsapp", whatsapp_config, "com.whatsapp"),
        ("telegram", telegram_config, "org.telegram.messenger"),
        ("signal", signal_config, "org.thoughtcrime.securesms"),
        ("messenger", messenger_config, "com.facebook.orca"),
        ("instagram", instagram_config, "com.instagram.android"),
    )

    def _package(self, module, package_name: str):
        for package in module.iter_active_packages():
            if package.package_name == package_name:
                return package
        raise AssertionError(f"package {package_name} not found")

    def test_legacy_two_arg_call(self) -> None:
        for _name, module, pkg_name in self.MODULES:
            package = self._package(module, pkg_name)
            targets = module.artifact_targets("/storage/emulated/0", package)
            self.assertGreater(len(targets), 0, msg=_name)

    def test_package_only_call(self) -> None:
        for _name, module, pkg_name in self.MODULES:
            package = self._package(module, pkg_name)
            targets = module.artifact_targets(package)
            self.assertGreater(len(targets), 0, msg=_name)

    def test_android_profile_kwarg(self) -> None:
        profile, layout = _profile_and_layout()
        for _name, module, pkg_name in self.MODULES:
            package = self._package(module, pkg_name)
            targets = module.artifact_targets(package, android_profile=profile, storage_layout=layout)
            self.assertGreater(len(targets), 0, msg=_name)

    def test_storage_layout_kwarg(self) -> None:
        _, layout = _profile_and_layout()
        package = whatsapp_config.WHATSAPP_PACKAGES["com.whatsapp"]
        targets = whatsapp_config.artifact_targets(package, storage_layout=layout)
        self.assertGreater(len(targets), 0)

    def test_capability_report_kwarg(self) -> None:
        package = whatsapp_config.WHATSAPP_PACKAGES["com.whatsapp"]
        report = {"storage_root": "/storage/emulated/0"}
        targets = whatsapp_config.artifact_targets(package, capability_report=report)
        self.assertGreater(len(targets), 0)

    def test_messenger_accepts_android_profile_without_error(self) -> None:
        """Regression: messenger_config previously rejected android_profile."""
        profile, layout = _profile_and_layout()
        package = self._package(messenger_config, "com.facebook.orca")
        targets = messenger_config.artifact_targets(
            "/storage/emulated/0",
            package,
            android_profile=profile,
            storage_layout=layout,
        )
        self.assertGreater(len(targets), 0)

    def test_instagram_accepts_android_profile_without_error(self) -> None:
        profile, layout = _profile_and_layout()
        package = self._package(instagram_config, "com.instagram.android")
        targets = instagram_config.artifact_targets(
            package,
            android_profile=profile,
            storage_layout=layout,
            capability_report={"storage_root": "/storage/emulated/0"},
        )
        self.assertGreater(len(targets), 0)


class PathProviderArtifactTargetsApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.profile, self.layout = _profile_and_layout()
        self.manufacturer = resolve_manufacturer_profile(self.profile.manufacturer, self.profile.brand)
        self.whatsapp_package = whatsapp_config.WHATSAPP_PACKAGES["com.whatsapp"]

    def test_whatsapp_provider_accepts_context_kwargs(self) -> None:
        provider = WhatsAppPathProvider(self.profile, self.layout, self.manufacturer)
        targets = provider.artifact_targets(
            self.whatsapp_package,
            android_profile=self.profile,
            storage_layout=self.layout,
            capability_report={"storage_root": "/storage/emulated/0"},
        )
        self.assertGreater(len(targets), 0)

    def test_telegram_provider_accepts_context_kwargs(self) -> None:
        package = next(telegram_config.iter_active_packages())
        provider = TelegramPathProvider(self.profile, self.layout, self.manufacturer)
        targets = provider.artifact_targets(package, android_profile=self.profile)
        self.assertGreater(len(targets), 0)

    def test_signal_provider_accepts_context_kwargs(self) -> None:
        package = next(signal_config.iter_active_packages())
        provider = SignalPathProvider(self.profile, self.layout, self.manufacturer)
        targets = provider.artifact_targets(package, storage_layout=self.layout)
        self.assertGreater(len(targets), 0)

    def test_browser_provider_accepts_context_kwargs(self) -> None:
        provider = BrowserPathProvider(self.profile, self.layout, self.manufacturer)
        result = provider.artifact_targets(
            None,
            android_profile=self.profile,
            storage_layout=self.layout,
            capability_report={},
        )
        self.assertIsInstance(result, list)


if __name__ == "__main__":
    unittest.main()
