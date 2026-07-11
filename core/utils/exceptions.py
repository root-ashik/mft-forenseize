"""Structured exception hierarchy for MFT-Pro.

Replacing silent failures (empty-string returns, bare ``except: pass``)
with typed exceptions makes acquisition failures visible to callers and
lets the UI/orchestration layers decide how to react, instead of guessing
from ambiguous return values.
"""

from __future__ import annotations

from typing import Optional


class MFTError(Exception):
    """Base class for all MFT-Pro application errors."""


class ADBError(MFTError):
    """Base class for ADB related failures."""


class ADBNotFoundError(ADBError):
    """Raised when no usable adb executable can be located."""


class ADBTimeoutError(ADBError):
    """Raised when an adb command exceeds its allotted timeout."""

    def __init__(self, command: str, timeout: float) -> None:
        self.command = command
        self.timeout = timeout
        super().__init__(f"ADB command timed out after {timeout}s: {command}")


class ADBCommandError(ADBError):
    """Raised when adb executes but returns a non-zero exit code."""

    def __init__(self, command: str, stderr: str = "", returncode: int | None = None) -> None:
        self.command = command
        self.stderr = stderr
        self.returncode = returncode
        detail = stderr.strip() or "no stderr output"
        super().__init__(f"ADB command failed ({returncode}): {command} :: {detail}")


class ExtractionError(MFTError):
    """Raised when an acquisition/extraction stage cannot complete."""


class HashingError(MFTError):
    """Raised when file hashing or manifest generation fails."""


class CaseError(MFTError):
    """Raised for invalid case/device management operations."""


class AcquisitionError(ExtractionError):
    """A structured, user-friendly acquisition failure.

    Wraps the low-level technical cause (an ``ADBError`` with raw stderr
    and exit codes, a timeout, etc.) so callers -- including
    ``ui/dashboard.py``, which just displays ``str(exc)`` -- get a clear
    sentence, while the full technical detail is preserved on ``.cause``
    for the acquisition log.
    """

    def __init__(self, stage: str, message: str, cause: Optional[BaseException] = None) -> None:
        self.stage = stage
        self.message = message
        self.cause = cause
        super().__init__(message)


def describe_acquisition_error(stage_label: str, exc: BaseException) -> str:
    """Translate a low-level exception into a short, user-friendly sentence."""
    if isinstance(exc, ADBTimeoutError):
        return (
            f"{stage_label} timed out while communicating with the device. "
            "Check the USB connection and try again."
        )
    if isinstance(exc, ADBCommandError):
        stderr = (exc.stderr or "").lower()
        if "no devices" in stderr or "device not found" in stderr or "device offline" in stderr:
            return f"{stage_label} failed: the device was disconnected or went offline during the transfer."
        if "permission denied" in stderr:
            return (
                f"{stage_label} failed: permission denied accessing device storage. "
                "Ensure USB debugging authorization is granted on the device."
            )
        return f"{stage_label} failed: the device rejected an ADB command."
    if isinstance(exc, ADBNotFoundError):
        return "Acquisition failed: no ADB executable could be found. Configure the ADB path and try again."
    if isinstance(exc, ADBError):
        return f"{stage_label} failed due to an ADB communication error."
    return f"{stage_label} failed: {exc}"


def wrap_acquisition_error(stage: str, stage_label: str, exc: BaseException) -> "AcquisitionError":
    """Build an :class:`AcquisitionError` with a friendly message for ``exc``."""
    return AcquisitionError(stage=stage, message=describe_acquisition_error(stage_label, exc), cause=exc)
