"""Safe wrappers for Qt/UI callbacks — log and continue, never terminate."""

from __future__ import annotations

import functools
import traceback
from typing import Any, Callable, TypeVar

from core.utils.logger import get_logger

logger = get_logger(__name__)

F = TypeVar("F", bound=Callable[..., Any])


def safe_callback(name: str = "ui_callback") -> Callable[[F], F]:
    """Decorator that catches exceptions in UI callbacks."""

    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return func(*args, **kwargs)
            except Exception as exc:
                logger.error("UI callback %s failed: %s", name, exc, exc_info=True)
                _record_ui_exception(name, exc)
                return None

        return wrapper  # type: ignore[return-value]

    return decorator


def safe_slot(func: F) -> F:
    """Alias for Qt slot methods."""
    return safe_callback(func.__qualname__)(func)


def _record_ui_exception(name: str, exc: Exception) -> None:
    try:
        from core.debug.crash_handler import record_handled_exception

        record_handled_exception(exc, origin=f"ui:{name}")
    except Exception:
        pass


def install_qt_exception_hook() -> None:
    """Best-effort Qt message hook for diagnostics (does not replace excepthook)."""
    try:
        from PySide6.QtCore import qInstallMessageHandler

        def _handler(mode, context, message):  # noqa: ANN001
            if "error" in str(message).lower() or "exception" in str(message).lower():
                logger.warning("Qt message [%s]: %s", mode, message)

        qInstallMessageHandler(_handler)
    except Exception:
        pass
