"""System Framework validation result type (mirrors the Browser/Messaging errors module)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List


@dataclass
class ParserValidationResult:
    is_valid: bool
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    @classmethod
    def ok(cls, *warnings: str) -> "ParserValidationResult":
        return cls(is_valid=True, warnings=list(warnings))

    @classmethod
    def fail(cls, *errors: str) -> "ParserValidationResult":
        return cls(is_valid=False, errors=list(errors))
