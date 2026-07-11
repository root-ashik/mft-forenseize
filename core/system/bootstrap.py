"""Factory helpers for a ready-to-use :class:`~core.system.engine.SystemEngine`.

Mirrors ``core/messaging/bootstrap.py`` / ``core/browser/bootstrap.py``:
concrete parsers are registered here only, so the framework itself
(``core/system/engine.py``, ``core/system/artifact_builder.py``, ...) never
needs to know which platform-specific parsers exist.
"""

from __future__ import annotations

from typing import Optional

from core.system.engine import SystemEngine
from core.system.parsers.android_system_parser import AndroidSystemParser


def create_system_engine(db_path: Optional[str] = None) -> SystemEngine:
    """Return a :class:`SystemEngine` with the built-in Android parser registered."""
    engine = SystemEngine(db_path)
    engine.register_parser(AndroidSystemParser())
    return engine
