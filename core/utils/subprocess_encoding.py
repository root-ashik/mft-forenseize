"""Standard subprocess text encoding for cross-platform ADB and tooling."""

from __future__ import annotations

# Never rely on the platform default encoding (cp1252 on Windows breaks UTF-8 adb output).
SUBPROCESS_TEXT_KWARGS = {
    "encoding": "utf-8",
    "errors": "replace",
}
