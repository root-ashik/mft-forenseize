"""Structured parser validation and error types for the Browser Framework."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class ParserValidationResult:
    """Outcome of validating one :class:`~core.browser.parser_base.ParserSource`."""

    is_valid: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    schema_version: Optional[int] = None
    missing_tables: List[str] = field(default_factory=list)

    @classmethod
    def ok(cls, *, schema_version: Optional[int] = None, warnings: Optional[List[str]] = None) -> "ParserValidationResult":
        return cls(is_valid=True, schema_version=schema_version, warnings=warnings or [])

    @classmethod
    def fail(cls, *errors: str, warnings: Optional[List[str]] = None) -> "ParserValidationResult":
        return cls(is_valid=False, errors=list(errors), warnings=warnings or [])


class BrowserParserError(Exception):
    """Base class for structured browser parser failures."""

    def __init__(self, message: str, *, warnings: Optional[List[str]] = None) -> None:
        super().__init__(message)
        self.warnings = warnings or []


class CorruptedDatabaseError(BrowserParserError):
    """Raised when an acquired database file cannot be opened or fails integrity checks."""


class UnsupportedSchemaError(BrowserParserError):
    """Raised when a database schema version or structure is not supported."""

    def __init__(
        self,
        message: str,
        *,
        schema_version: Optional[int] = None,
        missing_tables: Optional[List[str]] = None,
        warnings: Optional[List[str]] = None,
    ) -> None:
        super().__init__(message, warnings=warnings)
        self.schema_version = schema_version
        self.missing_tables = missing_tables or []
