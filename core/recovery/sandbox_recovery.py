"""Pull recoverable database fragments from app sandboxes via ``run-as``."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional

from core.utils.binary_validation import is_valid_acquired_binary


@dataclass(frozen=True)
class SandboxTarget:
    package_name: str
    label: str
    relative_paths: tuple[str, ...]


# WAL/SHM/journal files may retain recently deleted message or cache data.
SANDBOX_TARGETS: tuple[SandboxTarget, ...] = (
    SandboxTarget(
        "com.whatsapp",
        "WhatsApp Sandbox",
        (
            "databases/msgstore.db-wal",
            "databases/msgstore.db-shm",
            "databases/msgstore.db-journal",
            "databases/wa.db-wal",
            "databases/wa.db-shm",
            "files/.trash",
        ),
    ),
    SandboxTarget(
        "org.telegram.messenger",
        "Telegram Sandbox",
        (
            "files/cache4.db-wal",
            "files/cache4.db-shm",
            "files/account.db-wal",
            "files/account.db-shm",
        ),
    ),
    SandboxTarget(
        "org.thoughtcrime.securesms",
        "Signal Sandbox",
        (
            "databases/signal.db-wal",
            "databases/signal.db-shm",
        ),
    ),
    SandboxTarget(
        "com.facebook.orca",
        "Messenger Sandbox",
        (
            "databases/threads_db2-wal",
            "databases/threads_db2-shm",
        ),
    ),
)


def pull_sandbox_file(
    *,
    adb_path: str,
    package_name: str,
    relative_path: str,
    destination: Path,
    timeout: int = 120,
) -> bool:
    """Best-effort ``run-as`` pull of one sandbox file (debuggable / backup apps only)."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        destination.unlink()
    try:
        result = subprocess.run(
            [adb_path, "exec-out", "run-as", package_name, "cat", relative_path],
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        if result.returncode != 0 or not result.stdout or len(result.stdout) < 32:
            return False
        destination.write_bytes(result.stdout)
        if not destination.exists() or destination.stat().st_size == 0:
            return False
        if not is_valid_acquired_binary(destination):
            destination.unlink(missing_ok=True)
            return False
        return True
    except Exception:
        return False


def recover_sandbox_fragments(
    *,
    run_adb: Callable[..., str],
    evidence_root: Path,
    diagnostic: Callable[..., str],
) -> List[Dict[str, str]]:
    """Attempt sandbox recovery for known messaging packages."""
    from core.adb_manager import ADBManager

    manager = ADBManager()
    adb_path = manager.adb_path
    if not adb_path:
        diagnostic("INFO", "Sandbox recovery: ADB path unavailable")
        return []

    recovered: List[Dict[str, str]] = []
    staging = evidence_root / "recovered_sandbox"
    staging.mkdir(parents=True, exist_ok=True)

    for target in SANDBOX_TARGETS:
        diagnostic("INFO", f"Sandbox recovery: probing {target.package_name}")
        for relative_path in target.relative_paths:
            safe_name = f"{target.package_name.replace('.', '_')}__{relative_path.replace('/', '_')}"
            destination = staging / safe_name
            if pull_sandbox_file(
                adb_path=adb_path,
                package_name=target.package_name,
                relative_path=relative_path,
                destination=destination,
            ):
                diagnostic("INFO", f"Sandbox recovery: saved {target.package_name}:{relative_path}")
                recovered.append(
                    {
                        "package_name": target.package_name,
                        "label": target.label,
                        "relative_path": relative_path,
                        "local_path": str(destination),
                        "recovery_source": "sandbox_run_as",
                    }
                )
    return recovered
