"""Safe wrappers for external processes — failures become structured results."""

from __future__ import annotations

import sqlite3
import subprocess
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, TypeVar

from core.utils.subprocess_encoding import SUBPROCESS_TEXT_KWARGS

T = TypeVar("T")


@dataclass
class FailureResult:
    """Structured failure instead of an uncaught exception."""

    success: bool
    error_type: str = ""
    message: str = ""
    returncode: Optional[int] = None
    stderr: str = ""
    stdout: str = ""
    elapsed_seconds: float = 0.0
    traceback_text: str = field(default="", repr=False)

    @classmethod
    def ok(cls, stdout: str = "", **kwargs: Any) -> "FailureResult":
        return cls(success=True, stdout=stdout, **kwargs)

    @classmethod
    def fail(cls, message: str, *, error_type: str = "Error", **kwargs: Any) -> "FailureResult":
        return cls(success=False, message=message, error_type=error_type, **kwargs)

    @classmethod
    def from_exception(cls, exc: BaseException) -> "FailureResult":
        return cls(
            success=False,
            error_type=type(exc).__name__,
            message=str(exc),
            traceback_text="".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
        )


def safe_subprocess_run(
    args: list,
    *,
    timeout: Optional[float] = None,
    text: bool = True,
    capture_output: bool = True,
) -> FailureResult:
    """Run a subprocess; never raise."""
    from time import perf_counter

    start = perf_counter()
    try:
        run_kwargs: dict = {"timeout": timeout, "text": text, "capture_output": capture_output}
        if text:
            run_kwargs.update(SUBPROCESS_TEXT_KWARGS)
        result = subprocess.run(args, **run_kwargs)
        elapsed = perf_counter() - start
        if result.returncode != 0:
            return FailureResult.fail(
                message=(result.stderr or "").strip() or f"exit code {result.returncode}",
                error_type="SubprocessError",
                returncode=result.returncode,
                stderr=(result.stderr or "").strip(),
                stdout=(result.stdout or "").strip(),
                elapsed_seconds=elapsed,
            )
        return FailureResult.ok(stdout=(result.stdout or "").strip(), elapsed_seconds=elapsed)
    except subprocess.TimeoutExpired as exc:
        elapsed = perf_counter() - start
        return FailureResult.fail(
            message=f"timed out after {exc.timeout}s",
            error_type="TimeoutError",
            elapsed_seconds=elapsed,
        )
    except Exception as exc:
        elapsed = perf_counter() - start
        failure = FailureResult.from_exception(exc)
        failure.elapsed_seconds = elapsed
        return failure


def safe_call(func: Callable[..., T], *args: Any, **kwargs: Any) -> FailureResult:
    """Invoke ``func`` and capture any exception as a :class:`FailureResult`."""
    from time import perf_counter

    start = perf_counter()
    try:
        value = func(*args, **kwargs)
        result = FailureResult.ok(elapsed_seconds=perf_counter() - start)
        result.stdout = str(value) if value is not None else ""
        return result
    except Exception as exc:
        failure = FailureResult.from_exception(exc)
        failure.elapsed_seconds = perf_counter() - start
        return failure


def safe_sqlite_execute(db_path: str, sql: str, params: tuple = ()) -> FailureResult:
    """Execute a SQLite statement without raising."""
    try:
        conn = sqlite3.connect(db_path)
        try:
            conn.execute(sql, params)
            conn.commit()
        finally:
            conn.close()
        return FailureResult.ok()
    except Exception as exc:
        return FailureResult.from_exception(exc)


def safe_adb_run(run_adb: Callable[..., str], command, timeout: Optional[int] = None) -> FailureResult:
    """Wrap an ADB runner; return :class:`FailureResult` instead of raising."""
    from time import perf_counter

    start = perf_counter()
    try:
        output = run_adb(command, timeout=timeout) or ""
        return FailureResult.ok(stdout=output, elapsed_seconds=perf_counter() - start)
    except Exception as exc:
        failure = FailureResult.from_exception(exc)
        failure.elapsed_seconds = perf_counter() - start
        return failure
