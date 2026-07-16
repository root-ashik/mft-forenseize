"""Tests for application labels, categories, and icon helpers."""

from __future__ import annotations

from pathlib import Path

from core.applications.app_classifier import classify_package, humanize_package_name
from core.applications.app_labels import parse_dumpsys_labels, resolve_app_label
from core.applications.known_apps import known_app


def test_known_app_whatsapp():
    known = known_app("com.whatsapp")
    assert known is not None
    assert known[0] == "WhatsApp"
    assert known[1] == "messaging"


def test_humanize_package_name():
    assert humanize_package_name("com.adobe.scan.android") == "Adobe Scan"
    assert humanize_package_name("com.unknown.vendor.client") == "Vendor Client"


def test_classify_package_keywords():
    assert classify_package("com.mxtech.videoplayer.ad") == "video_player"
    assert classify_package("com.android.settings", system_app=True) == "system"


def test_parse_dumpsys_labels():
    text = """\
Packages:
  Package [com.example.app] (abcd):
    application-label='Example App'
    versionName=1.0
"""
    labels = parse_dumpsys_labels(text)
    assert labels["com.example.app"] == "Example App"


def test_resolve_app_label_priority():
    assert resolve_app_label("com.whatsapp") == "WhatsApp"
    assert (
        resolve_app_label(
            "com.custom.app",
            label_lookup={"com.custom.app": "Custom Label"},
        )
        == "Custom Label"
    )
