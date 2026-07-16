"""Tests for path discovery optimization (storage dedupe, probe cache, sequential discovery)."""

from __future__ import annotations

from typing import Any, Dict, List

from core.acquisition.discovery import run_discovery_pass
from core.acquisition.path_probe import PathProbeCache
from core.android.storage_profiles import StorageLayout, StorageVolume, dedupe_paths, normalize_storage_root


class _StubCollector:
    def __init__(self, name: str, label: str, roots: List[str]) -> None:
        self.name = name
        self.label = label
        self._roots = roots

    def get_remote_roots(self) -> List[str]:
        return list(self._roots)


class _StubContext:
    def __init__(self, run_adb, path_probe: PathProbeCache) -> None:
        self.run_adb = run_adb
        self.path_probe = path_probe
        self.discovery_timeout = 5
        self.discovered_files: Dict[str, List[str]] = {}
        self.messages: List[str] = []

    def diagnostic(self, _level: str, _message: str) -> None:
        pass


def test_normalize_storage_root_collapses_aliases():
    assert normalize_storage_root("/sdcard") == "/storage/emulated/0"
    assert normalize_storage_root("/storage/self/primary") == "/storage/emulated/0"
    assert normalize_storage_root("/storage/emulated") == "/storage/emulated/0"
    assert normalize_storage_root("/mnt/media/ABC") == "/mnt/media/ABC"


def test_dedupe_paths_removes_storage_permutations():
    paths = [
        "/storage/emulated/0",
        "/sdcard",
        "/storage/self/primary",
        "/storage/emulated/0/Download",
        "/sdcard/Download",
    ]
    deduped = dedupe_paths(paths)
    assert "/storage/emulated/0" in deduped
    assert "/sdcard" not in deduped
    assert "/storage/self/primary" not in deduped
    assert "/storage/emulated/0/Download" in deduped
    assert "/sdcard/Download" not in deduped


def test_storage_layout_unique_accessible_roots():
    layout = StorageLayout(
        primary_root="/storage/emulated/0",
        volumes=[
            StorageVolume(path="/sdcard", accessible=True, volume_type="emulated"),
            StorageVolume(path="/storage/self/primary", accessible=True, volume_type="emulated"),
            StorageVolume(path="/storage/ABCD-1234", accessible=True, volume_type="removable"),
        ],
    )
    roots = layout.unique_accessible_roots()
    assert len([r for r in roots if normalize_storage_root(r) == "/storage/emulated/0"]) == 1
    assert "/storage/ABCD-1234" in roots


def test_path_probe_cache_negative_caching():
    calls = 0

    def run_adb(command: Any, timeout: int = 5) -> str:
        nonlocal calls
        calls += 1
        return ""

    probe = PathProbeCache(run_adb, timeout=5)

    assert probe.exists("/missing/path") is False
    assert probe.exists("/missing/path") is False
    assert probe.du_bytes("/missing/path") == 0
    assert calls == 1


def test_path_probe_skips_du_when_missing():
    du_calls: List[str] = []

    def run_adb(command: Any, timeout: int = 5) -> str:
        cmd = " ".join(str(part) for part in command)
        if "du" in cmd:
            du_calls.append(cmd)
        return ""

    probe = PathProbeCache(run_adb, timeout=5)
    assert probe.du_bytes("/no/such/path") == 0
    assert du_calls == []


def test_run_discovery_pass_messaging_is_sequential_with_progress():
    order: List[str] = []

    def run_adb(command: Any, timeout: int = 5) -> str:
        cmd = " ".join(str(part) for part in command)
        if "| wc -l" in cmd:
            return "0"
        return "OK"

    probe = PathProbeCache(run_adb, timeout=5)
    ctx = _StubContext(run_adb, probe)
    collectors = {
        "whatsapp_media": _StubCollector("whatsapp_media", "WhatsApp", ["/storage/emulated/0/WhatsApp"]),
        "telegram_media": _StubCollector("telegram_media", "Telegram", ["/storage/emulated/0/Telegram"]),
        "signal_media": _StubCollector("signal_media", "Signal", ["/storage/emulated/0/Signal"]),
        "media_files": _StubCollector("media_files", "Media", ["/storage/emulated/0/DCIM"]),
    }

    def progress(stage: str, message: str, fraction: float) -> None:
        if message.startswith("Discovering"):
            order.append(stage)

    summary = run_discovery_pass(
        ctx,
        collectors,
        ["media_files", "whatsapp_media", "telegram_media", "signal_media"],
        progress_callback=progress,
    )

    assert order.index("whatsapp_media") < order.index("telegram_media")
    assert order.index("telegram_media") < order.index("signal_media")
    assert "whatsapp_media" in summary
    assert "telegram_media" in summary
