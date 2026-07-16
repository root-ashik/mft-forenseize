"""Universal path providers for messaging and browser artifacts (Phase 10.1)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.android.android_profile import AndroidProfile
from core.android.manufacturer_profiles import ManufacturerProfile
from core.android.storage_profiles import StorageLayout


def _dedupe(paths: Sequence[str]) -> Tuple[str, ...]:
    seen: set[str] = set()
    ordered: List[str] = []
    for path in paths:
        if path and path not in seen:
            seen.add(path)
            ordered.append(path)
    return tuple(ordered)


def _roots(storage: StorageLayout) -> List[str]:
    return [root.rstrip("/") for root in storage.unique_accessible_roots()]


class WhatsAppPathProvider:
    def __init__(self, profile: AndroidProfile, storage: StorageLayout, manufacturer: ManufacturerProfile) -> None:
        self.profile = profile
        self.storage = storage
        self.manufacturer = manufacturer

    def media_candidate_paths(self, package_name: str, media_folder: str, subfolder: str) -> Tuple[str, ...]:
        candidates: List[str] = []
        for root in _roots(self.storage):
            candidates.extend(
                [
                    f"{root}/Android/media/{package_name}/{media_folder}/Media/{subfolder}",
                    f"{root}/{media_folder}/Media/{subfolder}",
                    f"{root}/WhatsApp/Media/{subfolder}",
                    f"{root}/Android/media/{package_name}/Media/{subfolder}",
                    f"{root}/Android/media/{package_name}/{media_folder}/{subfolder}",
                    f"{root}/{media_folder}/{subfolder}",
                ]
            )
        return _dedupe(candidates)

    def artifact_targets(
        self,
        package: Any,
        *,
        android_profile: Optional[AndroidProfile] = None,
        storage_layout: Optional[StorageLayout] = None,
        capability_report: Optional[Dict[str, Any]] = None,
        **_ignored: Any,
    ) -> List[Any]:
        from core.messaging.whatsapp_config import WhatsAppArtifactTarget, MEDIA_SUBFOLDERS

        pkg = package.package_name
        media_paths: List[str] = []
        for sub in MEDIA_SUBFOLDERS:
            media_paths.extend(self.media_candidate_paths(pkg, package.media_folder_name, sub))

        roots = _roots(self.storage)
        primary = roots[0] if roots else self.storage.primary_root.rstrip("/")
        media_root = f"{primary}/Android/media/{pkg}/{package.media_folder_name}"
        legacy_media_root = f"{primary}/{package.media_folder_name}"

        db_paths = [f"{media_root}/Databases", f"{legacy_media_root}/Databases", f"/data/data/{pkg}/databases"]
        backup_paths = [
            f"{primary}/WhatsApp",
            f"{primary}/WhatsApp Business",
            f"{primary}/Download/WhatsApp",
            f"{primary}/Documents/WhatsApp",
            f"{primary}/Android/media/{pkg}/Backups",
            f"{media_root}/Backups",
            f"{media_root}/Backups/com.whatsapp",
            f"{media_root}/Databases",
        ]
        pref_paths = [f"/data/data/{pkg}/shared_prefs", f"{media_root}/shared_prefs"]
        log_paths = [f"{media_root}/Logs", f"{legacy_media_root}/Logs"]

        return [
            WhatsAppArtifactTarget(
                key=f"{pkg}.media",
                label=f"{package.display_name} Media",
                remote_paths=_dedupe(media_paths),
                evidence_subfolder="whatsapp_media",
            ),
            WhatsAppArtifactTarget(
                key=f"{pkg}.databases",
                label=f"{package.display_name} Databases",
                remote_paths=_dedupe(db_paths),
                evidence_subfolder="whatsapp_databases",
            ),
            WhatsAppArtifactTarget(
                key=f"{pkg}.preferences",
                label=f"{package.display_name} Preferences",
                remote_paths=_dedupe(pref_paths),
                evidence_subfolder="whatsapp_documents",
            ),
            WhatsAppArtifactTarget(
                key=f"{pkg}.logs",
                label=f"{package.display_name} Logs",
                remote_paths=_dedupe(log_paths),
                evidence_subfolder="logs",
            ),
            WhatsAppArtifactTarget(
                key=f"{pkg}.backups",
                label=f"{package.display_name} Backups",
                remote_paths=_dedupe(backup_paths),
                evidence_subfolder="whatsapp_documents",
            ),
            WhatsAppArtifactTarget(
                key=f"{pkg}.exports",
                label=f"{package.display_name} Chat Exports",
                remote_paths=_dedupe(
                    [
                        f"{primary}/Download/WhatsApp",
                        f"{primary}/Documents/WhatsApp",
                        f"{primary}/Download",
                    ]
                ),
                evidence_subfolder="whatsapp_chats",
            ),
        ]


class TelegramPathProvider:
    def __init__(self, profile: AndroidProfile, storage: StorageLayout, manufacturer: ManufacturerProfile) -> None:
        self.profile = profile
        self.storage = storage
        self.manufacturer = manufacturer

    def artifact_targets(
        self,
        package: Any,
        *,
        android_profile: Optional[AndroidProfile] = None,
        storage_layout: Optional[StorageLayout] = None,
        capability_report: Optional[Dict[str, Any]] = None,
        **_ignored: Any,
    ) -> List[Any]:
        from core.messaging.telegram_config import TelegramArtifactTarget, MEDIA_SUBFOLDERS

        pkg = package.package_name
        media_paths: List[str] = []
        db_paths: List[str] = [f"/data/data/{pkg}/files", f"/data/data/{pkg}/databases"]
        cache_paths: List[str] = [f"/data/data/{pkg}/cache"]
        export_paths: List[str] = []
        log_paths: List[str] = [f"/data/data/{pkg}/files/logs"]

        for root in _roots(self.storage):
            media_root = f"{root}/Android/media/{pkg}/{package.media_folder_name}"
            legacy_media_root = f"{root}/{package.media_folder_name}"
            for sub in MEDIA_SUBFOLDERS:
                media_paths.extend([f"{media_root}/{sub}", f"{legacy_media_root}/{sub}"])
            db_paths.extend([f"{media_root}/Databases", f"{legacy_media_root}/Databases"])
            cache_paths.extend([f"{media_root}/Cache"])
            export_paths.extend(
                [f"{root}/Download/Telegram", f"{root}/Documents/Telegram", f"{media_root}/Export"]
            )
            log_paths.extend([f"{media_root}/Logs", f"{legacy_media_root}/Logs"])

        return [
            TelegramArtifactTarget(
                key=f"{pkg}.media",
                label=f"{package.display_name} Media",
                remote_paths=_dedupe(media_paths),
                evidence_subfolder="telegram_media",
            ),
            TelegramArtifactTarget(
                key=f"{pkg}.trash",
                label=f"{package.display_name} Trash",
                remote_paths=_dedupe(
                    [
                        f"{root}/Android/media/{pkg}/{package.media_folder_name}/.Trash"
                        for root in _roots(self.storage)
                    ]
                    + [
                        f"{root}/{package.media_folder_name}/.Trash"
                        for root in _roots(self.storage)
                    ]
                ),
                evidence_subfolder="telegram_media",
            ),
            TelegramArtifactTarget(
                key=f"{pkg}.databases",
                label=f"{package.display_name} Databases",
                remote_paths=_dedupe(db_paths),
                evidence_subfolder="telegram_databases",
            ),
            TelegramArtifactTarget(
                key=f"{pkg}.cache",
                label=f"{package.display_name} Cache",
                remote_paths=_dedupe(cache_paths),
                evidence_subfolder="telegram_documents",
            ),
            TelegramArtifactTarget(
                key=f"{pkg}.preferences",
                label=f"{package.display_name} Preferences",
                remote_paths=(f"/data/data/{pkg}/shared_prefs",),
                evidence_subfolder="telegram_documents",
            ),
            TelegramArtifactTarget(
                key=f"{pkg}.logs",
                label=f"{package.display_name} Logs",
                remote_paths=_dedupe(log_paths),
                evidence_subfolder="logs",
            ),
            TelegramArtifactTarget(
                key=f"{pkg}.exports",
                label=f"{package.display_name} Exports",
                remote_paths=_dedupe(export_paths),
                evidence_subfolder="telegram_documents",
            ),
        ]


class SignalPathProvider:
    def __init__(self, profile: AndroidProfile, storage: StorageLayout, manufacturer: ManufacturerProfile) -> None:
        self.profile = profile
        self.storage = storage
        self.manufacturer = manufacturer

    def artifact_targets(
        self,
        package: Any,
        *,
        android_profile: Optional[AndroidProfile] = None,
        storage_layout: Optional[StorageLayout] = None,
        capability_report: Optional[Dict[str, Any]] = None,
        **_ignored: Any,
    ) -> List[Any]:
        from core.messaging.signal_config import SignalArtifactTarget, MEDIA_SUBFOLDERS

        pkg = package.package_name
        media_paths: List[str] = []
        attachment_paths = [f"/data/data/{pkg}/files/attachments"]
        avatar_paths = [f"/data/data/{pkg}/files/avatars"]
        db_paths = [f"/data/data/{pkg}/databases", f"/data/data/{pkg}/files"]
        backup_paths: List[str] = []
        log_paths = [f"/data/data/{pkg}/files/logs"]

        for root in _roots(self.storage):
            media_root = f"{root}/Android/media/{pkg}/{package.media_folder_name}"
            legacy_media_root = f"{root}/{package.media_folder_name}"
            for sub in MEDIA_SUBFOLDERS:
                media_paths.extend([f"{media_root}/{sub}", f"{legacy_media_root}/{sub}"])
            attachment_paths.extend([f"{media_root}/Signal Attachments"])
            avatar_paths.extend([f"{media_root}/Signal Avatars"])
            backup_paths.extend(
                [f"{root}/Download/Signal", f"{root}/Documents/Signal", f"{media_root}/Backups"]
            )
            log_paths.append(f"{media_root}/Logs")

        return [
            SignalArtifactTarget(
                key=f"{pkg}.media",
                label=f"{package.display_name} Media",
                remote_paths=_dedupe(media_paths),
                evidence_subfolder="signal_media",
            ),
            SignalArtifactTarget(
                key=f"{pkg}.attachments",
                label=f"{package.display_name} Attachments",
                remote_paths=_dedupe(attachment_paths),
                evidence_subfolder="signal_media",
            ),
            SignalArtifactTarget(
                key=f"{pkg}.avatars",
                label=f"{package.display_name} Avatars",
                remote_paths=_dedupe(avatar_paths),
                evidence_subfolder="signal_media",
            ),
            SignalArtifactTarget(
                key=f"{pkg}.databases",
                label=f"{package.display_name} Databases",
                remote_paths=_dedupe(db_paths),
                evidence_subfolder="signal_databases",
            ),
            SignalArtifactTarget(
                key=f"{pkg}.cache",
                label=f"{package.display_name} Cache",
                remote_paths=(f"/data/data/{pkg}/cache",),
                evidence_subfolder="signal_documents",
            ),
            SignalArtifactTarget(
                key=f"{pkg}.preferences",
                label=f"{package.display_name} Settings",
                remote_paths=(f"/data/data/{pkg}/shared_prefs",),
                evidence_subfolder="signal_documents",
            ),
            SignalArtifactTarget(
                key=f"{pkg}.logs",
                label=f"{package.display_name} Logs",
                remote_paths=_dedupe(log_paths),
                evidence_subfolder="logs",
            ),
            SignalArtifactTarget(
                key=f"{pkg}.backups",
                label=f"{package.display_name} Backups",
                remote_paths=_dedupe(backup_paths),
                evidence_subfolder="signal_documents",
            ),
        ]


class BrowserPathProvider:
    BROWSER_PACKAGES = (
        "com.android.chrome",
        "com.microsoft.emmx",
        "org.mozilla.firefox",
        "com.brave.browser",
        "com.sec.android.app.sbrowser",
        "com.opera.browser",
    )

    def __init__(self, profile: AndroidProfile, storage: StorageLayout, manufacturer: ManufacturerProfile) -> None:
        self.profile = profile
        self.storage = storage
        self.manufacturer = manufacturer
        packages = list(self.manufacturer.package_variations.get("browser", ()))
        self.packages = _dedupe(tuple(packages) + self.BROWSER_PACKAGES)

    def candidate_paths(self) -> Dict[str, List[str]]:
        result: Dict[str, List[str]] = {}
        for pkg in self.packages:
            paths: List[str] = []
            for root in _roots(self.storage):
                paths.extend(
                    [
                        f"/data/data/{pkg}",
                        f"{root}/Android/data/{pkg}",
                        f"{root}/Android/media/{pkg}",
                    ]
                )
            result[pkg] = list(_dedupe(paths))
        return result

    def artifact_targets(
        self,
        package: Any = None,
        *,
        android_profile: Optional[AndroidProfile] = None,
        storage_layout: Optional[StorageLayout] = None,
        capability_report: Optional[Dict[str, Any]] = None,
        **_ignored: Any,
    ) -> List[Any]:
        """Return browser path targets; unused context kwargs are accepted for API parity."""
        _ = (package, android_profile, storage_layout, capability_report, _ignored)
        return []
