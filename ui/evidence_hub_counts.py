"""Thread-safe evidence hub category counts (no Qt widgets)."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Dict, Optional

ProgressCallback = Callable[[int, int, str], None]


def compute_evidence_hub_counts(
    *,
    case_number: str,
    device_uid: Optional[str],
    cases_root: Path,
    progress: Optional[ProgressCallback] = None,
) -> Dict[str, int]:
    """Aggregate evidence hub card counts for a case/device scope."""
    if progress is not None:
        progress(0, 4, "Querying evidence database…")

    from database.repositories.evidence_repository import EvidenceRepository

    repo = EvidenceRepository()
    counts = repo.count_by_category(case_number=case_number, device_uid=device_uid)

    if progress is not None:
        progress(1, 4, "Mapping evidence categories…")

    mapped: Dict[str, int] = {}
    for key in (
        "images",
        "videos",
        "audio",
        "documents",
        "messages",
        "browser",
        "mail",
        "applications",
        "contacts",
        "calls",
        "deleted",
        "locations",
        "bookmarks",
        "timeline",
    ):
        mapped[key] = 0

    for category, count in counts.items():
        lower = (category or "").lower()
        if "image" in lower:
            mapped["images"] = mapped.get("images", 0) + count
        elif "video" in lower:
            mapped["videos"] = mapped.get("videos", 0) + count
        elif "audio" in lower:
            mapped["audio"] = mapped.get("audio", 0) + count
        elif "document" in lower:
            mapped["documents"] = mapped.get("documents", 0) + count
        elif "message" in lower or "chat" in lower:
            mapped["messages"] = mapped.get("messages", 0) + count
        elif "browser" in lower:
            mapped["browser"] = mapped.get("browser", 0) + count
        elif "mail" in lower or "email" in lower:
            mapped["mail"] = mapped.get("mail", 0) + count
        elif "contact" in lower:
            mapped["contacts"] = mapped.get("contacts", 0) + count
        elif "call" in lower:
            mapped["calls"] = mapped.get("calls", 0) + count
        elif "app" in lower:
            mapped["applications"] = mapped.get("applications", 0) + count
        elif "location" in lower or "gps" in lower or "map" in lower:
            mapped["locations"] = mapped.get("locations", 0) + count

    evidence_root = None
    if device_uid:
        candidate = cases_root / case_number / "devices" / device_uid / "evidence"
        if candidate.exists():
            evidence_root = candidate

    if progress is not None:
        progress(2, 5, "Counting installed applications…")
    if evidence_root is not None:
        mapped["applications"] = max(mapped.get("applications", 0), _installed_app_count(evidence_root))

    if progress is not None:
        progress(3, 5, "Loading contacts and calls…")
    if evidence_root is not None:
        mapped["contacts"] = max(mapped.get("contacts", 0), _device_contacts_count(evidence_root))
        mapped["calls"] = max(
            mapped.get("calls", 0),
            _call_logs_count(evidence_root, case_number=case_number, device_uid=device_uid),
        )
        mapped["browser"] = max(mapped.get("browser", 0), _browser_artifact_count(case_number, device_uid))
        mapped["mail"] = max(mapped.get("mail", 0), _mail_message_count(case_number))
    else:
        mapped["mail"] = max(mapped.get("mail", 0), _mail_message_count(case_number))

    if progress is not None:
        progress(4, 5, "Counting bookmarks…")
    try:
        mapped["bookmarks"] = repo.count(case_number=case_number, device_uid=device_uid, bookmark_flag=True)
    except Exception:
        mapped["bookmarks"] = 0

    try:
        mapped["deleted"] = repo.count(
            case_number=case_number,
            device_uid=device_uid,
            deleted_or_recovered=True,
        )
    except Exception:
        mapped["deleted"] = 0

    if progress is not None:
        progress(5, 5, "Finalizing statistics…")
    return mapped


def _installed_app_count(evidence_root: Path) -> int:
    try:
        from core.acquisition.app_inventory import AppListCategory, load_inventory_from_evidence

        entries = load_inventory_from_evidence(evidence_root)
        return sum(
            1
            for entry in entries
            if not entry.removed
            and entry.category
            in {
                AppListCategory.INSTALLED_USER.value,
                AppListCategory.INSTALLED_SYSTEM.value,
                AppListCategory.DISABLED_HIDDEN.value,
                AppListCategory.LAUNCHER_HIDDEN.value,
            }
        )
    except Exception:
        return 0


def _device_contacts_count(evidence_root: Path) -> int:
    try:
        from core.device.contacts_loader import load_device_contacts

        return len(load_device_contacts(evidence_root))
    except Exception:
        return 0


def _browser_artifact_count(case_number: str, device_uid: Optional[str]) -> int:
    try:
        from database.repositories.browser_search_repository import BrowserSearchFilters, BrowserSearchRepository

        return BrowserSearchRepository().count(
            BrowserSearchFilters(case_number=case_number, device_uid=device_uid)
        )
    except Exception:
        return 0


def _mail_message_count(case_number: str) -> int:
    try:
        from core.mail.mail_store import MailStore

        return MailStore(case_number).count_messages()
    except Exception:
        return 0


def _call_logs_count(evidence_root: Path, *, case_number: str, device_uid: Optional[str]) -> int:
    try:
        from core.device.calls_loader import load_contact_calls

        return len(
            load_contact_calls(
                evidence_root,
                case_number=case_number,
                device_uid=device_uid,
            )
        )
    except Exception:
        return 0
