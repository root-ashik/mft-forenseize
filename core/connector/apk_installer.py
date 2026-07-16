"""Robust ADB-based APK installation helpers."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, Tuple


def _install_succeeded(output: str) -> bool:
    text = (output or "").strip()
    if not text:
        return False
    if re.search(r"\bFailure\b", text, re.IGNORECASE):
        return False
    if re.search(r"\bSuccess\b", text, re.IGNORECASE):
        return True
    # Some adb builds only print a package name on success.
    return "error" not in text.lower() and "exception" not in text.lower()


def install_apk_via_adb(
    run_adb: Callable[..., str],
    apk_path: Path,
    *,
    timeout: int = 180,
) -> Tuple[bool, str]:
    """Try ``adb install`` with grant-all and test-apk flags."""
    path_text = str(apk_path.resolve())
    try:
        output = run_adb(["install", "-r", "-g", "-t", path_text], timeout=timeout)
        if _install_succeeded(output):
            return True, output
    except Exception as exc:
        first_error = str(exc)
    else:
        first_error = output or "adb install failed"

    return False, first_error


def install_apk_via_push_pm(
    run_adb: Callable[..., str],
    apk_path: Path,
    *,
    timeout: int = 180,
    remote_name: str = "mft-pro-connector.apk",
) -> Tuple[bool, str]:
    """Fallback: push APK to device temp and ``pm install``."""
    remote_path = f"/data/local/tmp/{remote_name}"
    path_text = str(apk_path.resolve())
    try:
        run_adb(["push", path_text, remote_path], timeout=timeout)
        output = run_adb(
            ["shell", "pm", "install", "-r", "-g", "-t", "--user", "0", remote_path],
            timeout=timeout,
        )
        try:
            run_adb(["shell", "rm", "-f", remote_path], timeout=15)
        except Exception:
            pass
        if _install_succeeded(output):
            return True, output
        return False, output or "pm install failed"
    except Exception as exc:
        return False, str(exc)


def install_apk_with_fallback(
    run_adb: Callable[..., str],
    apk_path: Path,
    *,
    timeout: int = 180,
) -> Tuple[bool, str]:
    """Install APK using direct adb install, then push+pm fallback."""
    ok, message = install_apk_via_adb(run_adb, apk_path, timeout=timeout)
    if ok:
        return True, message

    ok, fallback_message = install_apk_via_push_pm(run_adb, apk_path, timeout=timeout)
    if ok:
        return True, fallback_message

    combined = f"{message}\nFallback: {fallback_message}".strip()
    if "INSTALL_FAILED_UPDATE_INCOMPATIBLE" in combined:
        combined += (
            "\n\nTip: Uninstall any older connector app from the phone, then retry."
        )
    if "INSTALL_FAILED_USER_RESTRICTED" in combined:
        combined += (
            "\n\nTip: Enable Install via USB / disable Play Protect for USB installs on the device."
        )
    if "INSTALL_PARSE_FAILED_NO_CERTIFICATES" in combined:
        combined += (
            "\n\nTip: The APK was built unsigned. Rebuild with "
            ".\\scripts\\build_connector_apk.ps1 after updating connector-app."
        )
