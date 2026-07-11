"""Acquires lawfully-available Android system metadata (Phase 7.3.2/7.3.3).

Everything pulled here is readable via a plain (non-root) ``adb shell``
session: ``dumpsys package packages`` (installed apps + their requested/
granted permissions), ``df`` (storage volumes), ``getprop`` (device
identity + SIM/carrier properties), ``dumpsys wifi``, ``dumpsys
bluetooth_manager``, and ``dumpsys account`` (account type/name only, never
tokens). No command here requires root or privilege escalation, and none
of them can return authentication credentials.

Downloads/Recent Documents/Media metadata are deliberately **not**
collected here -- the existing :class:`~core.acquisition.downloads_collector.DownloadsCollector`,
:class:`~core.acquisition.document_collector.DocumentCollector`, and
:class:`~core.acquisition.media_collector.MediaCollector` already pull
those files; :class:`~core.system.parsers.android_system_parser.AndroidSystemParser`
reads their metadata directly from the already-acquired evidence folder
instead of re-acquiring anything.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from core.acquisition.base import BaseCollector


class SystemArtifactsCollector(BaseCollector):
    """Pulls raw ``dumpsys``/``getprop``/``df`` text dumps for later parsing."""

    name = "system_artifacts"
    label = "System Artifacts"

    #: ``(adb shell arguments, output filename)`` -- kept as one ordered
    #: list so a single failing command never prevents the rest from being
    #: attempted (matches ``BaseCollector``'s best-effort file pull style).
    COMMANDS: Tuple[Tuple[List[str], str], ...] = (
        (["shell", "dumpsys", "package", "packages"], "packages.txt"),
        (["shell", "df"], "storage.txt"),
        (["shell", "getprop"], "properties.txt"),
        (["shell", "dumpsys", "wifi"], "wifi.txt"),
        (["shell", "dumpsys", "bluetooth_manager"], "bluetooth.txt"),
        (["shell", "dumpsys", "account"], "accounts.txt"),
    )

    def get_remote_roots(self) -> List[str]:
        return []

    def collect(self) -> Dict[str, Any]:
        target_dir = self._ensure_dir(self.ctx.evidence_root / "system_metadata")
        collected: Dict[str, str] = {}
        errors: Dict[str, str] = {}

        for adb_args, filename in self.COMMANDS:
            output_path = target_dir / filename
            command_label = " ".join(adb_args)
            try:
                self.ctx.diagnostic("INFO", f"System Artifacts: {command_label} START")
                output = self.ctx.run_adb(adb_args, timeout=self.ctx.pull_timeout) or ""
                output_path.write_text(output, encoding="utf-8", errors="replace")
                self._append_evidence_index_entry(output_path, "System Metadata", "system_metadata", command_label)
                collected[filename] = str(output_path)
                self.ctx.diagnostic("INFO", f"System Artifacts: {command_label} END bytes={len(output)}")
            except Exception as exc:
                # Best-effort per command: a device that blocks one dumpsys
                # service (varies by OEM/Android version) should not lose
                # every other system artifact category.
                self.ctx.diagnostic("WARNING", f"System Artifacts: {command_label} failed :: {exc}")
                errors[filename] = str(exc)

        status = "success" if collected else "error"
        self.ctx.write_log("system_artifacts", status)
        if collected:
            self.ctx.log("SUCCESS", f"System artifacts saved to {target_dir}")
        else:
            self.ctx.log("ERROR", "System artifacts extraction failed for all categories")
        return {
            "status": status,
            "path": str(target_dir),
            "collected": collected,
            "errors": errors,
            "logs": [self.ctx.log("INFO", "Extracting system artifacts")],
        }
