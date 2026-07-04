import csv
import hashlib
import json
import mimetypes
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Callable, Dict, List, Optional

from database.case_manager import add_custody_event, create_device_record, load_case
from core.adb_manager import DISCOVERY_TIMEOUT, PULL_TIMEOUT, SHORT_TIMEOUT
from core.hashing_manager import HashingManager

IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp", "gif", "bmp", "tif", "tiff", "heic", "heif"}
VIDEO_EXTENSIONS = {"mp4", "mov", "avi", "mkv", "m4v", "3gp", "webm"}
AUDIO_EXTENSIONS = {"mp3", "wav", "m4a", "aac", "flac", "ogg", "amr"}
DOCUMENT_EXTENSIONS = {"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "rtf", "odt", "ods", "odp"}
TEXT_EXTENSIONS = {"txt", "log", "json", "csv", "xml", "md", "html", "htm"}
DATABASE_EXTENSIONS = {"db", "sqlite", "sqlite3", "db3", "sql"}
APK_EXTENSIONS = {"apk", "apks", "xapk"}


class ExtractionManager:
    def __init__(self, adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None):
        self.adb_manager = adb_manager
        self.case_path = Path(case_path)
        self.case_number = case_number or self.case_path.name
        self.device_id = device_id or "device_1"
        self.device_root = self.case_path / "devices" / self.device_id
        self.evidence_root = self.device_root / "evidence"
        self.hashing_manager = HashingManager(self.device_root)
        self.device_root.mkdir(parents=True, exist_ok=True)
        self.evidence_root.mkdir(parents=True, exist_ok=True)
        self.progress_callback: Optional[Callable[[int, Optional[str]], None]] = None
        self.log_callback: Optional[Callable[[str], None]] = None
        self.logs: List[str] = []
        self.evidence_index: List[Dict[str, Any]] = []
        self._prepare_structure()

    def set_progress_callback(self, callback: Callable[[int, Optional[str]], None]) -> "ExtractionManager":
        self.progress_callback = callback
        return self

    def set_log_callback(self, callback: Callable[[str], None]) -> "ExtractionManager":
        self.log_callback = callback
        return self

    def _prepare_structure(self) -> None:
        for folder in [
            self.evidence_root / "applications",
            self.evidence_root / "contacts",
            self.evidence_root / "accounts",
            self.evidence_root / "call_logs",
            self.evidence_root / "sms",
            self.evidence_root / "device_information",
            self.evidence_root / "browser_artifacts",
            self.evidence_root / "whatsapp_chats",
            self.evidence_root / "whatsapp_images",
            self.evidence_root / "whatsapp_videos",
            self.evidence_root / "whatsapp_audio",
            self.evidence_root / "whatsapp_documents",
            self.evidence_root / "whatsapp_databases",
            self.evidence_root / "images",
            self.evidence_root / "videos",
            self.evidence_root / "audio",
            self.evidence_root / "documents",
            self.evidence_root / "downloads",
            self.evidence_root / "timeline",
            self.evidence_root / "hashes",
            self.evidence_root / "logs",
            self.device_root / "hashes",
            self.device_root / "logs",
            self.device_root / "custody",
            self.device_root / "reports",
            self.device_root / "exports",
            self.device_root / "inventory",
            self.device_root / "timeline",
        ]:
            folder.mkdir(parents=True, exist_ok=True)

    def _emit_progress(self, percent: int, detail: Optional[str] = None) -> None:
        if self.progress_callback:
            try:
                self.progress_callback(percent, detail)
            except Exception as exc:
                self._log("ERROR", f"Progress callback failed: {exc}")
                self._write_log("progress_callback", f"error: {exc}")

    def _notify_log(self, message: str) -> None:
        if self.log_callback:
            try:
                self.log_callback(message)
            except Exception as exc:
                self._write_log("log_callback", f"error: {exc}")

    def _log(self, level: str, message: str) -> str:
        entry = f"[{level}] {message}"
        self.logs.append(entry)
        self._notify_log(entry)
        return entry

    def _diagnostic(self, level: str, message: str, emit_progress: bool = False, percent: Optional[int] = None) -> str:
        entry = self._log(level, message)
        self._write_log(message, level.lower())
        if emit_progress and percent is not None:
            self._emit_progress(percent, message)
        return entry

    def _format_adb_command(self, command: Any) -> str:
        if isinstance(command, (list, tuple)):
            return " ".join(str(part) for part in command)
        return str(command)

    def _run_adb(self, command: Any, timeout: Optional[int] = None) -> str:
        if hasattr(self.adb_manager, "run_adb"):
            command_text = self._format_adb_command(command)
            effective_timeout = SHORT_TIMEOUT if timeout is None else timeout
            start_time = perf_counter()
            self._diagnostic("ADB START", f"timeout={effective_timeout}s: {command_text}")
            try:
                output = self.adb_manager.run_adb(command, timeout=effective_timeout) or ""
            except TimeoutError as exc:
                elapsed = perf_counter() - start_time
                self._diagnostic("ADB TIMEOUT", f"after {elapsed:.2f}s timeout={effective_timeout}s: {command_text} :: {exc}")
                raise
            except Exception as exc:
                elapsed = perf_counter() - start_time
                self._diagnostic("ADB ERROR", f"after {elapsed:.2f}s timeout={effective_timeout}s: {command_text} :: {exc}")
                raise
            elapsed = perf_counter() - start_time
            self._diagnostic("ADB SUCCESS", f"after {elapsed:.2f}s timeout={effective_timeout}s: {command_text} output_length={len(output)}")
            return output
        raise RuntimeError("adb_manager must expose a run_adb method")

    def _ensure_dir(self, path: Path) -> Path:
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _write_json(self, path: Path, payload: Dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)

    def _write_text(self, path: Path, content: str, category: str, subcategory: str, source: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        self._append_evidence_index_entry(path, category, subcategory, source)

    def _append_evidence_index_entry(self, path: Path, category: str, subcategory: str, source: str) -> None:
        if not path.exists():
            return
        stat_result = path.stat()
        relative_path = path.relative_to(self.device_root).as_posix()
        self.evidence_index.append(
            {
                "category": category,
                "subcategory": subcategory,
                "path": relative_path,
                "size": stat_result.st_size,
                "hash": self._hash_file(path),
                "created": datetime.fromtimestamp(stat_result.st_ctime).isoformat(),
                "modified": datetime.fromtimestamp(stat_result.st_mtime).isoformat(),
                "source": source,
            }
        )

    def _hash_file(self, path: Path) -> str:
        sha256 = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                sha256.update(chunk)
        return sha256.hexdigest()

    def _write_log(self, action: str, status: str) -> None:
        log_path = self.device_root / "logs" / "acquisition.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(f"{timestamp}\t{action}\t{status}\n")

    def _create_metadata(self, info: Dict[str, Any]) -> None:
        metadata_path = self.device_root / "metadata.json"
        self._write_json(metadata_path, info)

    def _generate_hash_manifest(self) -> Dict[str, Any]:
        manifest_path = self.device_root / "hashes" / "manifest.json"
        if self.evidence_root.exists():
            entries = self.hashing_manager.hash_directory(
                self.evidence_root,
                case_number=self.case_number,
                device_uid=self.device_id,
            )
            result = self.hashing_manager.write_manifest(entries=entries, manifest_path=manifest_path)
            self._write_log("generate_hash_manifest", "success")
            self._log("SUCCESS", f"Hash manifest written to {manifest_path}")
            return result

        self._write_log("generate_hash_manifest", "empty")
        return {
            "manifest_json": str(manifest_path),
            "manifest_csv": str(manifest_path.with_suffix(".csv")),
            "entries": 0,
        }

    def _register_device(self, info: Dict[str, Any]) -> None:
        case_data = load_case(self.case_number)
        if case_data:
            create_device_record(
                self.case_number,
                self.device_id,
                {
                    "model": info.get("model", ""),
                    "manufacturer": info.get("manufacturer", ""),
                    "android_version": info.get("android_version", ""),
                    "serial": info.get("serial", ""),
                    "status": "acquired",
                },
            )
            add_custody_event(case_data["case_id"], "Device Added", f"Device registered: {self.device_id}")

    def _discover_remote_files(self, root_path: str) -> List[str]:
        self._diagnostic("INFO", f"REMOTE FILE LIST START timeout={DISCOVERY_TIMEOUT}s: {root_path}")
        output = self._run_adb(["shell", "find", root_path, "-type", "f"], timeout=DISCOVERY_TIMEOUT)
        if not output:
            self._diagnostic("WARNING", f"REMOTE FILE LIST EMPTY: {root_path}")
            return []

        files = [line.strip() for line in output.splitlines() if line.strip()]
        self._diagnostic("INFO", f"REMOTE FILE LIST END: {root_path} files={len(files)}")
        return files

    def _list_remote_files(self, root_path: str, extensions: List[str]) -> List[str]:
        if not extensions:
            return []

        files = self._discover_remote_files(root_path)
        if not files:
            return []

        allowed_suffixes = {ext.lower().lstrip(".") for ext in extensions}
        filtered_files = [
            path for path in files if Path(path).suffix.lower().lstrip(".") in allowed_suffixes
        ]
        self._diagnostic("INFO", f"REMOTE FILE LIST FILTERED: {root_path} files={len(filtered_files)}")
        return filtered_files

    def _categorize_artifact(self, source: str, file_path: Path) -> tuple[str, str]:
        path_text = str(file_path).lower()
        source_text = str(source).lower()
        suffix = file_path.suffix.lower().lstrip(".")
        guessed_mime, _ = mimetypes.guess_type(str(file_path))

        if "content://contacts" in source_text or "contacts" in source_text:
            return "Contacts", "contacts"
        if "pm list packages" in source_text or suffix in APK_EXTENSIONS:
            return "Applications", "applications"
        if "device_info" in path_text or "device_information" in path_text:
            return "Device Information", "device_information"
        if "whatsapp" in source_text or "com.whatsapp" in source_text or "whatsapp" in path_text:
            if suffix in IMAGE_EXTENSIONS or (guessed_mime or "").startswith("image/"):
                return "WhatsApp Images", "whatsapp_images"
            if suffix in VIDEO_EXTENSIONS or (guessed_mime or "").startswith("video/"):
                return "WhatsApp Videos", "whatsapp_videos"
            if suffix in AUDIO_EXTENSIONS or (guessed_mime or "").startswith("audio/"):
                return "WhatsApp Audio", "whatsapp_audio"
            if suffix in DATABASE_EXTENSIONS:
                return "WhatsApp Databases", "whatsapp_databases"
            return "WhatsApp Documents", "whatsapp_documents"
        if suffix in IMAGE_EXTENSIONS or (guessed_mime or "").startswith("image/"):
            return "Images", "images"
        if suffix in VIDEO_EXTENSIONS or (guessed_mime or "").startswith("video/"):
            return "Videos", "videos"
        if suffix in AUDIO_EXTENSIONS or (guessed_mime or "").startswith("audio/"):
            return "Audio", "audio"
        if suffix in DATABASE_EXTENSIONS or (guessed_mime or "").startswith("application/x-sqlite"):
            return "Databases", "databases"
        if suffix in DOCUMENT_EXTENSIONS or suffix in TEXT_EXTENSIONS or (guessed_mime or "").startswith("text/") or (guessed_mime or "").startswith("application/pdf"):
            return "Documents", "documents"
        if "download" in source_text or "download" in path_text:
            return "Downloads", "downloads"
        return "Documents", "documents"

    def _pull_remote_path(self, remote_path: str, local_path: Path, stage_label: Optional[str] = None, source_hint: str = "") -> bool:
        local_path = self._ensure_dir(local_path)
        stage_name = stage_label or Path(remote_path).name
        self._log("INFO", f"Extracting {stage_name}...")
        self._diagnostic("INFO", f"ADB PULL START timeout={PULL_TIMEOUT}s: {remote_path} -> {local_path}")

        try:
            files = self._discover_remote_files(remote_path)
            if not files:
                self._diagnostic("INFO", f"No files discovered under {remote_path}")
                return True

            file_count = len(files)
            self._diagnostic("INFO", f"Large folder check stage={stage_name} files={file_count}")
            for index, remote_file in enumerate(files, start=1):
                relative_path = Path(remote_file)
                try:
                    relative_path = relative_path.relative_to(remote_path)
                except ValueError:
                    relative_path = Path(remote_file).name

                local_file = local_path / relative_path
                local_file.parent.mkdir(parents=True, exist_ok=True)
                self._diagnostic("INFO", f"Extracting {stage_name} [{index}/{file_count}] -> {remote_file}")
                try:
                    self._run_adb(["pull", remote_file, str(local_file)], timeout=PULL_TIMEOUT)
                except TimeoutError:
                    self._diagnostic("ADB TIMEOUT", f"{stage_name} {remote_file}")
                    return False
                except Exception as exc:
                    self._diagnostic("ADB ERROR", f"{stage_name} {remote_file} :: {exc}")
                    return False
                if local_file.exists():
                    category, subcategory = self._categorize_artifact(source_hint or remote_file, local_file)
                    target_dir = self._ensure_dir(self.evidence_root / subcategory)
                    target_path = target_dir / local_file.name
                    if target_path.exists():
                        target_path.unlink()
                    target_path.write_bytes(local_file.read_bytes())
                    self._append_evidence_index_entry(target_path, category, subcategory, source_hint or remote_file)
            self._diagnostic("INFO", f"ADB PULL END timeout={PULL_TIMEOUT}s: {remote_path} -> {local_path}")
            return True
        except Exception as exc:
            self._diagnostic("ADB ERROR", f"{stage_name} :: {exc}")
            return False

    def _build_evidence_index(self) -> List[Dict[str, Any]]:
        entries: List[Dict[str, Any]] = []
        if not self.evidence_root.exists():
            return entries
        for file_path in sorted(self.evidence_root.rglob("*")):
            if not file_path.is_file():
                continue
            if file_path.name == "evidence_index.json":
                continue
            relative_path = file_path.relative_to(self.device_root).as_posix()
            category, subcategory = self._categorize_artifact(str(file_path), file_path)
            stat_result = file_path.stat()
            entries.append(
                {
                    "category": category,
                    "subcategory": subcategory,
                    "path": relative_path,
                    "size": stat_result.st_size,
                    "hash": self._hash_file(file_path),
                    "created": datetime.fromtimestamp(stat_result.st_ctime).isoformat(),
                    "modified": datetime.fromtimestamp(stat_result.st_mtime).isoformat(),
                    "source": str(file_path),
                }
            )
        return entries

    def _write_evidence_index(self) -> None:
        self.evidence_index = self._build_evidence_index()
        self._write_json(self.device_root / "evidence_index.json", self.evidence_index)

    def extract_device_information(self) -> Dict[str, Any]:
        output_path = self._ensure_dir(self.evidence_root / "device_information") / "device_info.json"
        try:
            self._diagnostic("INFO", "Device Info: get_device_info START")
            if hasattr(self.adb_manager, "get_device_info"):
                info = self.adb_manager.get_device_info()
            else:
                info = {
                    "model": "Unknown",
                    "manufacturer": "Unknown",
                    "android_version": "Unknown",
                    "serial": "Unknown",
                    "battery": "Unknown",
                    "storage": "Unknown",
                }
            self._diagnostic("INFO", "Device Info: get_device_info END")

            self._diagnostic("INFO", f"Device Info: write_json START -> {output_path}")
            self._write_json(output_path, info)
            self._create_metadata(info)
            self._register_device(info)
            self._append_evidence_index_entry(output_path, "Device Information", "device_information", "device_info")
            self._diagnostic("INFO", f"Device Info: write_json/register END -> {output_path}")
            self._write_log("extract_device_information", "success")
            self._log("SUCCESS", f"Device information saved to {output_path}")
            return {
                "status": "success",
                "path": str(output_path),
                "data": info,
                "logs": [self._log("INFO", "Extracting device information")],
            }
        except Exception as exc:
            self._log("ERROR", f"Device information extraction failed: {exc}")
            return {
                "status": "error",
                "path": str(output_path),
                "error": str(exc),
                "logs": [self._log("ERROR", f"Device information extraction failed: {exc}")],
            }

    def extract_installed_apps(self) -> Dict[str, Any]:
        output_path = self._ensure_dir(self.evidence_root / "applications") / "packages.txt"
        try:
            self._diagnostic("INFO", "Apps: package list START")
            packages = self._run_adb(["shell", "pm", "list", "packages", "-f"])
            self._diagnostic("INFO", f"Apps: package list END output_length={len(packages)}")
            self._write_text(output_path, packages or "", "Applications", "applications", "adb shell pm list packages -f")
            self._write_log("extract_installed_apps", "success")
            self._log("SUCCESS", f"Installed apps saved to {output_path}")
            return {
                "status": "success",
                "path": str(output_path),
                "logs": [self._log("INFO", "Extracting installed apps")],
            }
        except Exception as exc:
            self._log("ERROR", f"Installed apps extraction failed: {exc}")
            return {
                "status": "error",
                "path": str(output_path),
                "error": str(exc),
                "logs": [self._log("ERROR", f"Installed apps extraction failed: {exc}")],
            }

    def extract_contacts(self) -> Dict[str, Any]:
        output_path = self._ensure_dir(self.evidence_root / "contacts") / "contacts.txt"
        try:
            self._diagnostic("INFO", "Contacts: query START")
            contacts = self._run_adb(["shell", "content", "query", "--uri", "content://contacts/phones/"])
            self._write_text(output_path, contacts or "", "Contacts", "contacts", "content://contacts/phones/")
            self._write_log("extract_contacts", "success")
            self._log("SUCCESS", f"Contacts saved to {output_path}")
            return {"status": "success", "path": str(output_path), "logs": [self._log("INFO", "Extracting contacts")]}
        except Exception as exc:
            self._log("ERROR", f"Contacts extraction failed: {exc}")
            return {"status": "error", "path": str(output_path), "error": str(exc), "logs": [self._log("ERROR", f"Contacts extraction failed: {exc}")]}

    def extract_media_files(self) -> Dict[str, Any]:
        target_dir = self.evidence_root
        try:
            remote_paths = [
                "/storage/emulated/0/DCIM",
                "/storage/emulated/0/Pictures",
                "/storage/emulated/0/Movies",
            ]
            for remote_path in remote_paths:
                self._diagnostic("INFO", f"Media: pull path START -> {remote_path}")
                pulled = self._pull_remote_path(remote_path, target_dir / Path(remote_path).name, stage_label=Path(remote_path).name, source_hint=remote_path)
                self._diagnostic("INFO", f"Media: pull path END -> {remote_path} success={pulled}")
                if not pulled:
                    raise RuntimeError(f"Media extraction failed for {remote_path}")
            self._write_log("extract_media", "success")
            self._log("SUCCESS", f"Media files saved to {target_dir}")
            return {"status": "success", "path": str(target_dir), "logs": [self._log("INFO", "Extracting media files")]}
        except Exception as exc:
            self._log("ERROR", f"Media extraction failed: {exc}")
            return {"status": "error", "path": str(target_dir), "error": str(exc), "logs": [self._log("ERROR", f"Media extraction failed: {exc}")]}

    def extract_downloads(self) -> Dict[str, Any]:
        target_dir = self._ensure_dir(self.evidence_root / "downloads")
        try:
            self._diagnostic("INFO", "Downloads: pull START -> /storage/emulated/0/Download")
            pulled = self._pull_remote_path("/storage/emulated/0/Download", target_dir, stage_label="Downloads", source_hint="/storage/emulated/0/Download")
            self._diagnostic("INFO", f"Downloads: pull END -> /storage/emulated/0/Download success={pulled}")
            if not pulled:
                raise RuntimeError("Downloads extraction failed")
            self._write_log("extract_downloads", "success")
            self._log("SUCCESS", f"Downloads saved to {target_dir}")
            return {"status": "success", "path": str(target_dir), "logs": [self._log("INFO", "Extracting downloads")]}
        except Exception as exc:
            self._log("ERROR", f"Downloads extraction failed: {exc}")
            return {"status": "error", "path": str(target_dir), "error": str(exc), "logs": [self._log("ERROR", f"Downloads extraction failed: {exc}")]}

    def extract_documents(self) -> Dict[str, Any]:
        target_dir = self._ensure_dir(self.evidence_root / "documents")
        try:
            extensions = ["pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt"]
            files = self._list_remote_files("/storage/emulated/0", extensions)
            self._diagnostic("INFO", f"Documents: pull loop START files={len(files)}")
            had_failure = False
            for index, remote_path in enumerate(files, start=1):
                relative_path = Path(remote_path.replace("/storage/emulated/0/", "", 1))
                local_path = target_dir / relative_path
                local_path.parent.mkdir(parents=True, exist_ok=True)
                self._diagnostic("INFO", f"Documents: pull file START timeout={PULL_TIMEOUT}s {index}/{len(files)} -> {remote_path}")
                try:
                    self._run_adb(["pull", remote_path, str(local_path)], timeout=PULL_TIMEOUT)
                except Exception as exc:
                    had_failure = True
                    self._diagnostic("ADB ERROR", f"Documents file failed: {remote_path} :: {exc}")
                    continue
                if local_path.exists():
                    category, subcategory = self._categorize_artifact(remote_path, local_path)
                    self._append_evidence_index_entry(local_path, category, subcategory, remote_path)
                self._diagnostic("INFO", f"Documents: pull file END timeout={PULL_TIMEOUT}s {index}/{len(files)} -> {remote_path}")
            self._diagnostic("INFO", f"Documents: pull loop END files={len(files)}")
            if had_failure:
                raise RuntimeError("One or more document pulls failed")
            self._write_log("extract_documents", "success")
            self._log("SUCCESS", f"Documents saved to {target_dir}")
            return {"status": "success", "path": str(target_dir), "logs": [self._log("INFO", "Extracting documents")]}
        except Exception as exc:
            self._log("ERROR", f"Documents extraction failed: {exc}")
            return {"status": "error", "path": str(target_dir), "error": str(exc), "logs": [self._log("ERROR", f"Documents extraction failed: {exc}")]}

    def extract_music(self) -> Dict[str, Any]:
        target_dir = self._ensure_dir(self.evidence_root / "audio")
        try:
            self._diagnostic("INFO", "Music: pull START -> /storage/emulated/0/Music")
            pulled = self._pull_remote_path("/storage/emulated/0/Music", target_dir, stage_label="Music", source_hint="/storage/emulated/0/Music")
            self._diagnostic("INFO", f"Music: pull END -> /storage/emulated/0/Music success={pulled}")
            if not pulled:
                raise RuntimeError("Music extraction failed")
            self._write_log("extract_music", "success")
            self._log("SUCCESS", f"Music saved to {target_dir}")
            return {"status": "success", "path": str(target_dir), "logs": [self._log("INFO", "Extracting music")]}
        except Exception as exc:
            self._log("ERROR", f"Music extraction failed: {exc}")
            return {"status": "error", "path": str(target_dir), "error": str(exc), "logs": [self._log("ERROR", f"Music extraction failed: {exc}")]}

    def extract_whatsapp_media(self) -> Dict[str, Any]:
        target_dir = self._ensure_dir(self.evidence_root / "whatsapp_media")
        try:
            self._diagnostic("INFO", "WhatsApp: pull START -> /storage/emulated/0/Android/media/com.whatsapp/")
            pulled = self._pull_remote_path("/storage/emulated/0/Android/media/com.whatsapp/", target_dir, stage_label="WhatsApp Media", source_hint="/storage/emulated/0/Android/media/com.whatsapp/")
            self._diagnostic("INFO", f"WhatsApp: pull END -> /storage/emulated/0/Android/media/com.whatsapp/ success={pulled}")
            if not pulled:
                raise RuntimeError("WhatsApp media extraction failed")
            self._write_log("extract_whatsapp_media", "success")
            self._log("SUCCESS", f"WhatsApp media saved to {target_dir}")
            return {"status": "success", "path": str(target_dir), "logs": [self._log("INFO", "Extracting WhatsApp media")]}
        except Exception as exc:
            self._log("ERROR", f"WhatsApp media extraction failed: {exc}")
            return {"status": "error", "path": str(target_dir), "error": str(exc), "logs": [self._log("ERROR", f"WhatsApp media extraction failed: {exc}")]}

    def extract_file_system_inventory(self) -> Dict[str, Any]:
        inventory_path = self._ensure_dir(self.evidence_root / "logs") / "file_inventory.csv"
        try:
            rows: List[Dict[str, Any]] = []
            self._diagnostic("INFO", f"Inventory: local scan START -> {self.device_root}")
            for file_path in self.device_root.rglob("*"):
                if file_path.is_file():
                    relative_path = file_path.relative_to(self.device_root)
                    rows.append(
                        {
                            "path": str(relative_path).replace("\\", "/"),
                            "filename": file_path.name,
                            "size": file_path.stat().st_size,
                            "modified_time": file_path.stat().st_mtime,
                        }
                    )
            self._diagnostic("INFO", f"Inventory: local scan END files={len(rows)}")

            self._diagnostic("INFO", f"Inventory: write csv START -> {inventory_path}")
            with inventory_path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=["path", "filename", "size", "modified_time"])
                writer.writeheader()
                writer.writerows(rows)
            self._diagnostic("INFO", f"Inventory: write csv END -> {inventory_path}")
            self._append_evidence_index_entry(inventory_path, "Logs", "logs", "inventory")

            self._write_log("extract_file_inventory", "success")
            self._log("SUCCESS", f"File inventory saved to {inventory_path}")
            return {"status": "success", "path": str(inventory_path), "logs": [self._log("INFO", "Generating file inventory")]}
        except Exception as exc:
            self._log("ERROR", f"File inventory generation failed: {exc}")
            return {"status": "error", "path": str(inventory_path), "error": str(exc), "logs": [self._log("ERROR", f"File inventory generation failed: {exc}")]}

    def run_full_acquisition(self) -> Dict[str, Any]:
        self.logs = []
        self.evidence_index = []
        self._emit_progress(0, "Starting acquisition")
        self._log("INFO", "Creating evidence structure")
        self._write_log("Acquisition Started", "started")
        case_data = load_case(self.case_number)
        if case_data:
            add_custody_event(case_data["case_id"], "Acquisition Started", f"Acquisition started for device {self.device_id}")

        modules = [
            ("device_information", "Device Info", self.extract_device_information, 10, 15),
            ("installed_apps", "Apps", self.extract_installed_apps, 20, 25),
            ("contacts", "Contacts", self.extract_contacts, 25, 30),
            ("media_files", "Media", self.extract_media_files, 35, 40),
            ("downloads", "Downloads", self.extract_downloads, 50, 55),
            ("documents", "Documents", self.extract_documents, 65, 70),
            ("music", "Music", self.extract_music, 80, 85),
            ("whatsapp_media", "WhatsApp", self.extract_whatsapp_media, 90, 95),
            ("file_system_inventory", "Inventory", self.extract_file_system_inventory, 95, 100),
        ]

        results: Dict[str, Any] = {}
        for name, label, method, start_percent, end_percent in modules:
            stage_start = perf_counter()
            self._log("INFO", f"Starting {label}")
            self._diagnostic("INFO", f"STAGE START: {label}", emit_progress=True, percent=start_percent)
            try:
                result = method()
            except Exception as exc:
                elapsed = perf_counter() - stage_start
                self._diagnostic("ERROR", f"STAGE ERROR after {elapsed:.2f}s: {label} :: {exc}", emit_progress=True, percent=end_percent)
                self._log("INFO", f"Continuing acquisition after {label} failure")
                results[name] = {"status": "error", "error": str(exc)}
            else:
                results[name] = result
                elapsed = perf_counter() - stage_start
                self._diagnostic(
                    "INFO",
                    f"STAGE END after {elapsed:.2f}s: {label} status={result.get('status', 'unknown')}",
                    emit_progress=True,
                    percent=end_percent,
                )

        self._diagnostic("INFO", "STAGE START: Hash Manifest", emit_progress=True, percent=100)
        manifest_start = perf_counter()
        manifest_result = self._generate_hash_manifest()
        self._diagnostic(
            "INFO",
            f"STAGE END after {perf_counter() - manifest_start:.2f}s: Hash Manifest entries={manifest_result.get('entries', 0)}",
            emit_progress=True,
            percent=100,
        )
        self._write_evidence_index()
        evidence_root = self.device_root / "evidence"
        self._diagnostic("INFO", f"SUMMARY START: evidence_root={evidence_root}")
        files_acquired = sum(1 for item in evidence_root.rglob("*") if item.is_file()) if evidence_root.exists() else 0
        folders_acquired = sum(1 for item in evidence_root.rglob("*") if item.is_dir()) if evidence_root.exists() else 0
        total_size = sum(item.stat().st_size for item in evidence_root.rglob("*") if item.is_file()) if evidence_root.exists() else 0
        summary = {
            "files_acquired": files_acquired,
            "folders_acquired": folders_acquired,
            "evidence_files": len(self.evidence_index),
            "total_size": total_size,
            "hashes_generated": manifest_result.get("entries", 0),
            "hash_count": len(self.evidence_index),
        }
        self._write_json(self.device_root / "acquisition_summary.json", summary)
        self._diagnostic("INFO", f"SUMMARY END: files={files_acquired} folders={folders_acquired} size={total_size}")

        self._log("SUCCESS", "Extraction complete")
        self._write_log("Acquisition Completed", "completed")
        case_data = load_case(self.case_number)
        if case_data:
            add_custody_event(case_data["case_id"], "Acquisition Completed", f"Acquisition completed for device {self.device_id}")
        self._emit_progress(100, "Extraction complete")
        return {
            "status": "success",
            "case_path": str(self.case_path),
            "device_root": str(self.device_root),
            "results": results,
            "summary": summary,
            "manifest": manifest_result,
            "logs": self.logs,
        }


def extract_device_information(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_device_information()


def extract_installed_apps(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_installed_apps()


def extract_contacts(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_contacts()


def extract_media_files(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_media_files()


def extract_downloads(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_downloads()


def extract_documents(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_documents()


def extract_music(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_music()


def extract_whatsapp_media(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_whatsapp_media()


def extract_file_system_inventory(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_file_system_inventory()


def extract_device_info(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    return extract_device_information(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
