"""Centralized logging configuration for MFT-Pro.

Provides a single ``get_logger()`` entry point used across the codebase in
place of scattered ``print()`` calls. Logs are written to both the console
and a rotating file under ``logs/`` at the project root, so acquisition
activity is always recoverable for later review -- and the same handlers
can be reused by a future GUI log panel by attaching another handler to
the root ``mft_pro`` logger.
"""

from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path
from typing import Optional

ROOT_LOGGER_NAME = "mft_pro"
LOG_DIR = Path(__file__).resolve().parent.parent.parent / "logs"
LOG_FILE = LOG_DIR / "mft-pro.log"

_configured = False


def _configure_root_logger() -> logging.Logger:
    global _configured
    root_logger = logging.getLogger(ROOT_LOGGER_NAME)

    if _configured:
        return root_logger

    root_logger.setLevel(logging.DEBUG)
    root_logger.propagate = False

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
        )
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(formatter)
        root_logger.addHandler(file_handler)
    except OSError:
        # Filesystem may be read-only in some environments; console logging
        # alone is still functional so acquisition can proceed.
        root_logger.warning("Unable to open log file at %s; file logging disabled.", LOG_FILE)

    _configured = True
    return root_logger


def get_logger(name: Optional[str] = None) -> logging.Logger:
    """Return a module-scoped logger nested under the ``mft_pro`` root logger.

    Args:
        name: Typically ``__name__`` of the calling module.
    """
    _configure_root_logger()
    if name:
        return logging.getLogger(f"{ROOT_LOGGER_NAME}.{name}")
    return logging.getLogger(ROOT_LOGGER_NAME)


def add_gui_log_handler(handler: logging.Handler) -> None:
    """Attach an additional handler (e.g. a future Qt log panel) to the root logger."""
    _configure_root_logger()
    logging.getLogger(ROOT_LOGGER_NAME).addHandler(handler)
