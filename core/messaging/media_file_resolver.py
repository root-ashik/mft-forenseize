"""Resolve acquired media files on disk for conversation message preview."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from database.repositories.evidence_repository import EvidenceRepository

_MEDIA_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp",
    ".mp4", ".3gp", ".mkv", ".webm", ".mov",
    ".opus", ".ogg", ".mp3", ".m4a", ".aac", ".amr", ".wav",
    ".pdf", ".doc", ".docx",
}

_WHATSAPP_MEDIA_DIRS = (
    "whatsapp_images",
    "whatsapp_videos",
    "whatsapp_audio",
    "whatsapp_documents",
    "whatsapp_media",
    "WhatsApp Images",
    "WhatsApp Video",
    "WhatsApp Voice Notes",
    "WhatsApp Audio",
    "WhatsApp Documents",
    "WhatsApp Animated Gifs",
    "WhatsApp Stickers",
)

_TELEGRAM_MEDIA_DIRS = (
    "telegram_images",
    "telegram_videos",
    "telegram_audio",
    "telegram_documents",
    "telegram_media",
    "Telegram Images",
    "Telegram Video",
    "Telegram Documents",
    "Telegram Audio",
    "Telegram Voice Messages",
    "Telegram Animated Gifs",
    "Telegram Stickers",
    "Telegram Profile Photos",
)

_MEDIA_DIRS = _WHATSAPP_MEDIA_DIRS + _TELEGRAM_MEDIA_DIRS

_WHATSAPP_EVIDENCE_CATEGORIES = (
    "WhatsApp Images",
    "WhatsApp Videos",
    "WhatsApp Audio",
    "WhatsApp Documents",
)

_TELEGRAM_EVIDENCE_CATEGORIES = (
    "Telegram Images",
    "Telegram Videos",
    "Telegram Audio",
    "Telegram Documents",
    "Telegram Databases",
)


class MediaFileResolver:
    """Index evidence media by basename and resolve WhatsApp-style filenames."""

    def __init__(self, evidence_root: Optional[Path | str]) -> None:
        self.evidence_root = Path(evidence_root) if evidence_root else None
        self._index: Dict[str, Path] = {}
        self._evidence_by_filename: Dict[str, Dict[str, Any]] = {}
        self._loaded = False
        self._evidence_loaded = False

    def load(self) -> None:
        if self._loaded or not self.evidence_root or not self.evidence_root.exists():
            self._loaded = True
            return
        for folder in _MEDIA_DIRS:
            root = self.evidence_root / folder
            if root.is_dir():
                self._index_folder(root)
        for folder in _MEDIA_DIRS:
            for root in self.evidence_root.rglob(folder):
                if root.is_dir():
                    self._index_folder(root)
        self._loaded = True

    def load_from_evidence_repository(
        self,
        evidence_repository: "EvidenceRepository",
        case_number: str,
        device_uid: str,
    ) -> None:
        """Index already-registered evidence rows for filename-based lookup."""
        if self._evidence_loaded:
            return
        for category in _WHATSAPP_EVIDENCE_CATEGORIES + _TELEGRAM_EVIDENCE_CATEGORIES:
            rows = evidence_repository.filter(
                case_number=case_number,
                device_uid=device_uid,
                category=category,
                limit=10000,
            )
            for row in rows:
                self._index_evidence_row(row)
        rows = evidence_repository.filter(
            case_number=case_number,
            device_uid=device_uid,
            category_prefix="WhatsApp",
            limit=10000,
        )
        for row in rows:
            self._index_evidence_row(row)
        rows = evidence_repository.filter(
            case_number=case_number,
            device_uid=device_uid,
            category_prefix="Telegram",
            limit=10000,
        )
        for row in rows:
            self._index_evidence_row(row)
        self._evidence_loaded = True

    def _index_evidence_row(self, row: Dict[str, Any]) -> None:
        filename = (row.get("filename") or "").strip()
        if not filename:
            return
        keys = {
            filename.lower(),
            Path(filename).stem.lower(),
            filename.upper(),
        }
        for key in keys:
            if key:
                self._evidence_by_filename.setdefault(key, row)
        for field in ("path", "destination_path", "source_path"):
            path_text = row.get(field)
            if not path_text:
                continue
            basename = Path(str(path_text)).name
            if basename:
                self._evidence_by_filename.setdefault(basename.lower(), row)
                self._evidence_by_filename.setdefault(basename.upper(), row)

    def _index_folder(self, folder: Path) -> None:
        try:
            for path in folder.rglob("*"):
                if not path.is_file():
                    continue
                suffix = path.suffix.lower()
                if suffix and suffix not in _MEDIA_EXTENSIONS and suffix not in {"", ".enc"}:
                    continue
                key = path.name.lower()
                self._index.setdefault(key, path)
                stem = path.stem.lower()
                self._index.setdefault(stem, path)
                if path.name.upper().startswith(("IMG-", "VID-", "PTT-", "DOC-", "STK-", "AUD-")):
                    self._index.setdefault(path.name.upper(), path)
        except OSError:
            return

    def resolve(self, hint: Optional[str]) -> Optional[Path]:
        if not hint:
            return None
        self.load()
        text = str(hint).strip().replace("\\", "/")
        if not text:
            return None
        basename = Path(text).name
        candidates: List[str] = [
            basename.lower(),
            Path(basename).stem.lower(),
            basename.upper(),
            text.lower(),
        ]
        for candidate in candidates:
            if candidate in self._index:
                return self._index[candidate]
        if self.evidence_root:
            direct = self.evidence_root / text
            if direct.is_file():
                return direct
            for sub in _MEDIA_DIRS:
                candidate = self.evidence_root / sub / basename
                if candidate.is_file():
                    return candidate
        return None

    def resolve_evidence(self, hint: Optional[str]) -> Optional[Dict[str, Any]]:
        """Return a registered evidence row when the filename is already indexed."""
        if not hint:
            return None
        basename = Path(str(hint).strip().replace("\\", "/")).name
        if not basename:
            return None
        for key in (basename.lower(), basename.upper(), Path(basename).stem.lower()):
            row = self._evidence_by_filename.get(key)
            if row:
                return row
        return None
