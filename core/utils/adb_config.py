"""ADB executable resolution and configuration.

Replaces the previous hardcoded absolute path to a specific vendor's
bundled adb binary. Resolution order:

1. Explicit path passed by the caller (e.g. ``ADBManager(adb_path=...)``).
2. ``MFT_PRO_ADB_PATH`` environment variable.
3. ``adb_path`` key in the JSON settings file (``config/settings.json``).
4. Common install locations for Android SDK platform-tools and known
   forensic tool bundles.
5. ``adb`` resolved from the system ``PATH``.

The GUI Settings screen is expected to eventually write to the same
settings file (see :func:`save_adb_path`), at which point option 3 will
reflect user choices made in the interface.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Optional

from core.utils.exceptions import ADBNotFoundError
from core.utils.logger import get_logger

logger = get_logger(__name__)

ENV_VAR_NAME = "MFT_PRO_ADB_PATH"
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SETTINGS_PATH = PROJECT_ROOT / "config" / "settings.json"

DEFAULT_SHORT_TIMEOUT = 30
DEFAULT_DISCOVERY_TIMEOUT = 60
DEFAULT_PULL_TIMEOUT = 1800

_COMMON_ADB_LOCATIONS = (
    # Standard Android SDK platform-tools installs.
    Path.home() / "AppData" / "Local" / "Android" / "Sdk" / "platform-tools" / "adb.exe",
    Path.home() / "Android" / "Sdk" / "platform-tools" / "adb",
    Path("/usr/lib/android-sdk/platform-tools/adb"),
    Path("/opt/android-sdk/platform-tools/adb"),
    Path("C:/Android/platform-tools/adb.exe"),
    # Known forensic tool bundles that ship their own adb binary.
    Path(r"C:\Program Files\Oxygen Forensics\Oxygen Forensic Detective\DeviceExtractor\adb\v\v1.0.40\adb.v40\adb.exe"),
)


def _read_settings_file() -> dict:
    if not SETTINGS_PATH.exists():
        return {}
    try:
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Failed to read %s: %s", SETTINGS_PATH, exc)
        return {}


def save_adb_path(adb_path: str) -> None:
    """Persist a user-selected adb path to the settings file.

    Intended for a future GUI settings screen; safe to call today.
    """
    settings = _read_settings_file()
    settings["adb_path"] = adb_path
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    logger.info("Saved adb path to settings file: %s", adb_path)


def resolve_adb_path(explicit_path: Optional[str] = None) -> str:
    """Resolve the adb executable path using the documented precedence order.

    Raises:
        ADBNotFoundError: if no valid adb executable could be located.
    """
    candidates = []

    if explicit_path:
        candidates.append(("explicit argument", Path(explicit_path)))

    env_path = os.environ.get(ENV_VAR_NAME)
    if env_path:
        candidates.append((f"{ENV_VAR_NAME} environment variable", Path(env_path)))

    settings_path = _read_settings_file().get("adb_path")
    if settings_path:
        candidates.append(("settings file", Path(settings_path)))

    for location in _COMMON_ADB_LOCATIONS:
        candidates.append(("common install location", location))

    for source, path in candidates:
        if path.exists():
            logger.debug("Resolved adb path from %s: %s", source, path)
            return str(path)

    which_result = shutil.which("adb")
    if which_result:
        logger.debug("Resolved adb path from system PATH: %s", which_result)
        return which_result

    raise ADBNotFoundError(
        "Could not locate an adb executable. Set the MFT_PRO_ADB_PATH "
        "environment variable, add an 'adb_path' entry to "
        f"{SETTINGS_PATH}, or ensure adb is on the system PATH."
    )


def resolve_adb_path_or_none(explicit_path: Optional[str] = None) -> Optional[str]:
    """Same as :func:`resolve_adb_path` but returns ``None`` instead of raising.

    Useful for constructing manager objects at import/startup time without
    crashing the application when no device tooling is installed yet.
    """
    try:
        return resolve_adb_path(explicit_path)
    except ADBNotFoundError as exc:
        logger.warning(str(exc))
        return None
