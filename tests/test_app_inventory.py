"""Tests for Android app inventory parsing and classification."""

from __future__ import annotations

from core.acquisition.app_inventory import (
    AppListCategory,
    build_app_inventory,
    parse_launcher_packages,
    parse_pm_list_packages_f,
    parse_pm_list_packages_plain,
    summarize_inventory,
)


def test_parse_pm_list_packages_f():
    text = "\n".join(
        [
            "package:/data/app/com.example-1/base.apk=com.example",
            "package:/system/app/Settings/Settings.apk=com.android.settings",
        ]
    )
    mapping = parse_pm_list_packages_f(text)
    assert mapping["com.example"] == "/data/app/com.example-1/base.apk"
    assert mapping["com.android.settings"].endswith("Settings.apk")


def test_build_app_inventory_separates_installed_and_downloaded():
    entries = build_app_inventory(
        installed_all={
            "com.user.app": "/data/app/com.user.app/base.apk",
            "com.removed.app": "/data/app/com.removed.app/base.apk",
        },
        installed_user={"com.user.app": "/data/app/com.user.app/base.apk"},
        installed_system={},
        downloaded_removed={"com.removed.app": "/data/app/com.removed.app/base.apk"},
        disabled_packages={"com.user.app"},
        launcher_packages={"com.other.launcher"},
    )
    by_package = {entry.package_name: entry for entry in entries}
    assert by_package["com.user.app"].category == AppListCategory.DISABLED_HIDDEN.value
    assert by_package["com.user.app"].hidden is True
    assert by_package["com.removed.app"].category == AppListCategory.DOWNLOADED_REMOVED.value
    assert by_package["com.removed.app"].removed is True


def test_launcher_hidden_detection():
    entries = build_app_inventory(
        installed_all={"com.hidden.app": "/data/app/com.hidden.app/base.apk"},
        installed_user={"com.hidden.app": "/data/app/com.hidden.app/base.apk"},
        installed_system={},
        downloaded_removed={},
        disabled_packages=set(),
        launcher_packages=set(),
    )
    entry = entries[0]
    assert entry.category == AppListCategory.LAUNCHER_HIDDEN.value
    assert entry.hidden is True
    assert entry.launcher_visible is False


def test_parse_launcher_packages():
    text = "com.whatsapp/com.whatsapp.Main\npackage:com.telegram.messenger"
    packages = parse_launcher_packages(text)
    assert "com.whatsapp" in packages
    assert "com.telegram.messenger" in packages


def test_summarize_inventory():
    entries = build_app_inventory(
        installed_all={"com.a": "/data/a.apk", "com.b": "/data/b.apk"},
        installed_user={"com.a": "/data/a.apk"},
        installed_system={"com.b": "/data/b.apk"},
        downloaded_removed={},
        disabled_packages=set(),
        launcher_packages={"com.a"},
    )
    summary = summarize_inventory(entries)
    assert summary["total"] == 2
    assert summary["installed_user"] == 1
    assert summary["installed_system"] == 1


def test_parse_pm_list_packages_plain():
    text = "package:com.disabled.app\npackage:com.other.app"
    packages = parse_pm_list_packages_plain(text)
    assert packages == {"com.disabled.app", "com.other.app"}
