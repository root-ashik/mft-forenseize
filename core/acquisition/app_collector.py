"""Collects installed applications, APK files, and app inventory metadata."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from core.acquisition.app_inventory import (
    AppInventoryEntry,
    build_app_inventory,
    inventory_to_json,
    parse_launcher_packages,
    parse_pm_list_packages_f,
    parse_pm_list_packages_plain,
    summarize_inventory,
)
from core.acquisition.base import BaseCollector
from core.applications.app_classifier import classify_package
from core.applications.app_labels import resolve_app_label


class AppCollector(BaseCollector):
    """Acquire package lists, classify apps, and pull accessible APK files."""

    name = "installed_apps"
    label = "Apps"

    def _shell(self, *args: str) -> str:
        return self.ctx.run_adb(["shell", *args], timeout=self.ctx.discovery_timeout)

    def _pm_list_f(self, *flags: str) -> Dict[str, str]:
        cmd = ["pm", "list", "packages", "-f", *flags]
        return parse_pm_list_packages_f(self._shell(*cmd))

    def _pm_list_plain(self, *flags: str) -> Set[str]:
        cmd = ["pm", "list", "packages", *flags]
        return parse_pm_list_packages_plain(self._shell(*cmd))

    def _launcher_packages(self) -> Set[str]:
        try:
            output = self._shell(
                "cmd",
                "package",
                "query-activities",
                "--brief",
                "-a",
                "android.intent.action.MAIN",
                "-c",
                "android.intent.category.LAUNCHER",
            )
            packages = parse_launcher_packages(output)
            if packages:
                return packages
        except Exception:
            pass
        try:
            return parse_launcher_packages(
                self._shell("pm", "list", "packages", "-3", "-e")
            )
        except Exception:
            return set()

    def _pull_apk(self, entry: AppInventoryEntry, apk_dir: Path) -> None:
        remote_path = entry.apk_path
        if not remote_path or not remote_path.endswith(".apk"):
            return
        safe_name = entry.package_name.replace(".", "_")
        local_apk = apk_dir / f"{safe_name}.apk"
        if local_apk.exists() and local_apk.stat().st_size > 0:
            entry.apk_acquired = True
            entry.local_apk_path = str(local_apk.relative_to(self.ctx.device_root).as_posix())
            return
        try:
            self.ctx.run_adb(["pull", remote_path, str(local_apk)], timeout=self.ctx.pull_timeout)
            if local_apk.exists() and local_apk.stat().st_size > 0:
                entry.apk_acquired = True
                entry.local_apk_path = str(local_apk.relative_to(self.ctx.device_root).as_posix())
                self._append_evidence_index_entry(
                    local_apk,
                    "Applications",
                    "applications",
                    f"apk:{entry.package_name}",
                    source_path=remote_path,
                )
        except Exception as exc:
            self.ctx.diagnostic("INFO", f"APK pull skipped {entry.package_name}: {exc}")

    def collect(self) -> Dict[str, Any]:
        apps_dir = self._ensure_dir(self.ctx.evidence_root / "applications")
        apk_dir = self._ensure_dir(apps_dir / "apks")
        errors: List[str] = []

        try:
            self.ctx.diagnostic("INFO", "Apps: inventory START")
            installed_all = self._pm_list_f()
            installed_user = self._pm_list_f("-3")
            installed_system = self._pm_list_f("-s")
            downloaded_removed = self._pm_list_f("-u")
            disabled_packages = self._pm_list_plain("-d")
            launcher_packages = self._launcher_packages()

            for label, data in (
                ("packages_all.txt", installed_all),
                ("packages_user_installed.txt", installed_user),
                ("packages_system_installed.txt", installed_system),
                ("packages_downloaded_removed.txt", downloaded_removed),
            ):
                lines = [f"package:{path}={package}" for package, path in sorted(data.items())]
                self._write_text(
                    apps_dir / label,
                    "\n".join(lines) + ("\n" if lines else ""),
                    "Applications",
                    "applications",
                    f"adb shell pm list packages -f ({label})",
                )

            disabled_path = apps_dir / "packages_disabled_hidden.txt"
            self._write_text(
                disabled_path,
                "\n".join(f"package:{package}" for package in sorted(disabled_packages)) + "\n",
                "Applications",
                "applications",
                "adb shell pm list packages -d",
            )

            entries = build_app_inventory(
                installed_all=installed_all,
                installed_user=installed_user,
                installed_system=installed_system,
                downloaded_removed=downloaded_removed,
                disabled_packages=disabled_packages,
                launcher_packages=launcher_packages,
            )
            for entry in entries:
                entry.app_label = resolve_app_label(entry.package_name)
                entry.metadata["functional_category"] = classify_package(
                    entry.package_name,
                    system_app=entry.system_app,
                )

            self.ctx.diagnostic("INFO", f"Apps: pulling APKs count={len(entries)}")
            for index, entry in enumerate(entries, start=1):
                if entry.removed or not entry.apk_path:
                    continue
                if index % 25 == 0:
                    self.ctx.diagnostic("INFO", f"Apps: APK pull progress {index}/{len(entries)}")
                self._pull_apk(entry, apk_dir)

            inventory_path = apps_dir / "applications_inventory.json"
            inventory_path.write_text(inventory_to_json(entries), encoding="utf-8")
            self._append_evidence_index_entry(
                inventory_path,
                "Applications",
                "applications",
                "applications_inventory.json",
                source_path="applications_inventory.json",
            )

            summary = summarize_inventory(entries)
            self.ctx.write_log("extract_installed_apps", "success")
            self.ctx.log(
                "SUCCESS",
                f"Apps: {summary['total']} packages, {summary['apk_acquired']} APKs saved to {apps_dir}",
            )
            return {
                "status": "success",
                "path": str(apps_dir),
                "summary": summary,
                "logs": [self.ctx.log("INFO", "Extracting installed apps and APK files")],
            }
        except Exception as exc:
            self.ctx.log("ERROR", f"Installed apps extraction failed: {exc}")
            errors.append(str(exc))
            return {
                "status": "error",
                "path": str(apps_dir),
                "error": str(exc),
                "errors": errors,
                "logs": [self.ctx.log("ERROR", f"Installed apps extraction failed: {exc}")],
            }
