"""ADB (Android Debug Bridge) command execution.

Executable discovery now lives in :mod:`core.utils.adb_config` instead of
a hardcoded vendor-specific path. Low-level command execution
(:meth:`ADBManager.run_adb`) raises structured exceptions from
:mod:`core.utils.exceptions` on failure so callers (acquisition
collectors in particular) can distinguish "no device", "command failed",
and "timed out" instead of silently receiving an empty string.

The convenience status helpers (:meth:`is_device_connected`,
:meth:`get_device_info`) intentionally catch those exceptions internally
and degrade to their previous "Not Connected" / "Unknown" fallbacks, since
they are polled continuously by the dashboard UI and must never raise.
"""

from __future__ import annotations

import re
import subprocess
import sys
from typing import Dict, List, Optional, Union

from core.acquisition.discovery import discover_storage_root
from core.utils.adb_config import (
    DEFAULT_DISCOVERY_TIMEOUT,
    DEFAULT_PULL_TIMEOUT,
    DEFAULT_SHORT_TIMEOUT,
    resolve_adb_path_or_none,
)
from core.utils.exceptions import ADBCommandError, ADBError, ADBNotFoundError, ADBTimeoutError
from core.utils.logger import get_logger
from core.utils.subprocess_encoding import SUBPROCESS_TEXT_KWARGS

try:
    from core.debug.safe_process import FailureResult, safe_subprocess_run
except ImportError:  # pragma: no cover
    FailureResult = None  # type: ignore
    safe_subprocess_run = None  # type: ignore

logger = get_logger(__name__)

SHORT_TIMEOUT = DEFAULT_SHORT_TIMEOUT
DISCOVERY_TIMEOUT = DEFAULT_DISCOVERY_TIMEOUT
PULL_TIMEOUT = DEFAULT_PULL_TIMEOUT

# Resolved once at import time (env var -> settings file -> common install
# locations -> system PATH). May be None if no adb executable is found;
# ADBManager re-attempts resolution lazily in that case.
ADB_PATH = resolve_adb_path_or_none()


def _kill_process_tree(proc: subprocess.Popen) -> None:
    """Terminate an adb child and, on Windows, its entire process tree."""
    try:
        if proc.poll() is None:
            proc.kill()
    except Exception:
        pass
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        pass
    if sys.platform == "win32" and proc.pid:
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=5,
                **SUBPROCESS_TEXT_KWARGS,
            )
        except Exception:
            pass


class ADBManager:
    def __init__(
        self,
        adb_path: Optional[str] = None,
        short_timeout: int = SHORT_TIMEOUT,
        discovery_timeout: int = DISCOVERY_TIMEOUT,
        pull_timeout: int = PULL_TIMEOUT,
    ) -> None:
        self._explicit_adb_path = adb_path
        self._resolved_adb_path = adb_path or ADB_PATH
        self.short_timeout = short_timeout
        self.discovery_timeout = discovery_timeout
        self.pull_timeout = pull_timeout

    @property
    def adb_path(self) -> Optional[str]:
        if self._resolved_adb_path is None:
            self._resolved_adb_path = resolve_adb_path_or_none(self._explicit_adb_path)
        return self._resolved_adb_path

    def run_adb(self, command: Union[str, List[str]], timeout: Optional[int] = None) -> str:
        """Execute an adb command and return its stdout.

        Raises:
            ADBNotFoundError: no adb executable is configured/found.
            ADBTimeoutError: the command exceeded ``timeout`` seconds.
            ADBCommandError: adb ran but returned a non-zero exit code.
        """
        adb_path = self.adb_path
        if not adb_path:
            raise ADBNotFoundError(
                "No adb executable configured. Set the MFT_PRO_ADB_PATH "
                "environment variable or configure it in settings."
            )

        args = command.split() if isinstance(command, str) else list(command)
        effective_timeout = self.short_timeout if timeout is None else timeout
        adb_command = [adb_path] + args
        command_text = " ".join(adb_command)
        logger.debug("ADB START: %s", command_text)

        try:
            proc = subprocess.Popen(
                adb_command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                **SUBPROCESS_TEXT_KWARGS,
            )
            try:
                stdout, stderr = proc.communicate(timeout=effective_timeout)
            except subprocess.TimeoutExpired as exc:
                _kill_process_tree(proc)
                logger.error("ADB TIMEOUT after %ss: %s", exc.timeout, command_text)
                raise ADBTimeoutError(command_text, exc.timeout) from exc
        except OSError as exc:
            logger.error("ADB ERROR: %s :: %s", command_text, exc)
            raise ADBCommandError(command_text, stderr=str(exc)) from exc

        if proc.returncode != 0:
            stderr_text = (stderr or "").strip()
            logger.warning("ADB non-zero exit (%s): %s :: %s", proc.returncode, command_text, stderr_text)
            raise ADBCommandError(command_text, stderr=stderr_text, returncode=proc.returncode)

        stdout_text = (stdout or "").strip()
        logger.debug("ADB SUCCESS: %s", command_text)
        return stdout_text

    def run_adb_safe(self, command: Union[str, List[str]], timeout: Optional[int] = None):
        """Execute adb and return :class:`FailureResult` instead of raising."""
        if safe_subprocess_run is None:
            try:
                return FailureResult.ok(stdout=self.run_adb(command, timeout=timeout))  # type: ignore[union-attr]
            except Exception as exc:
                return FailureResult.from_exception(exc)  # type: ignore[union-attr]
        adb_path = self.adb_path
        if not adb_path:
            return FailureResult.fail(  # type: ignore[union-attr]
                "No adb executable configured",
                error_type="ADBNotFoundError",
            )
        args = command.split() if isinstance(command, str) else list(command)
        effective_timeout = self.short_timeout if timeout is None else timeout
        return safe_subprocess_run([adb_path] + args, timeout=effective_timeout)  # type: ignore[misc]

    def is_device_connected(self) -> bool:
        """Return whether an authorized device is attached. Never raises."""
        try:
            output = self.run_adb("devices", timeout=self.short_timeout)
        except ADBError as exc:
            logger.warning("Device connectivity check failed: %s", exc)
            return False

        logger.debug("adb devices output:\n%s", output)
        return any("\tdevice" in line for line in output.splitlines())

    def _safe_query(self, command: Union[str, List[str]], timeout: Optional[int] = None) -> str:
        try:
            return self.run_adb(command, timeout=timeout or self.short_timeout)
        except ADBError as exc:
            logger.warning("ADB query failed (%s): %s", command, exc)
            return ""

    def get_device_info(self) -> Dict[str, str]:
        """Return best-effort device identity/status fields. Never raises."""
        info = {
            "model": "Not Connected",
            "manufacturer": "Not Connected",
            "android_version": "Not Connected",
            "serial": "Not Connected",
            "battery": "Not Connected",
            "storage": "Not Connected",
        }

        if not self.is_device_connected():
            return info

        info["model"] = self._safe_query("shell getprop ro.product.model") or "Unknown"
        info["manufacturer"] = self._safe_query("shell getprop ro.product.manufacturer") or "Unknown"
        info["android_version"] = self._safe_query("shell getprop ro.build.version.release") or "Unknown"
        info["serial"] = self._safe_query("get-serialno") or "Unknown"

        battery_output = self._safe_query("shell dumpsys battery")
        match = re.search(r"level:\s*(\d+)", battery_output, re.IGNORECASE)
        info["battery"] = f"{match.group(1)}%" if match else "Unknown"

        storage_root = discover_storage_root(self.run_adb, timeout=self.short_timeout)
        storage_output = self._safe_query(f"shell df {storage_root}")
        try:
            lines = [line.strip() for line in storage_output.splitlines() if line.strip()]
            if len(lines) < 2:
                raise ValueError("No storage data returned")

            parts = lines[1].split()
            if len(parts) < 5:
                raise ValueError("Unexpected storage output format")

            total_gb = float(parts[1]) / 1024 / 1024
            used_gb = float(parts[2]) / 1024 / 1024
            free_gb = float(parts[3]) / 1024 / 1024

            info["storage"] = f"Total: {total_gb:.2f} GB | Used: {used_gb:.2f} GB | Free: {free_gb:.2f} GB"
        except (ValueError, IndexError) as exc:
            logger.warning("Failed to parse storage output: %s", exc)
            info["storage"] = "Unknown"

        return info


adb_manager = ADBManager()


def run_adb(command: Union[str, List[str]]) -> str:
    return adb_manager.run_adb(command)


def is_device_connected() -> bool:
    return adb_manager.is_device_connected()


def get_device_info() -> Dict[str, str]:
    return adb_manager.get_device_info()


if __name__ == "__main__":
    print("ADB Path:", adb_manager.adb_path)
    print("Connected:", is_device_connected())
    print("Device Info:")
    print(get_device_info())
