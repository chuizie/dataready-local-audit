"""Structured, value-safe errors used by DataReady."""

from __future__ import annotations

from enum import IntEnum, StrEnum
from typing import TypeAlias

from pydantic import BaseModel, ConfigDict, Field, computed_field

SafeScalar: TypeAlias = str | int | float | bool | None
SafeContextValue: TypeAlias = SafeScalar | list[str] | list[int]


class ErrorCode(StrEnum):
    """Stable phase 0/1 error codes."""

    CONFIG_NOT_FOUND = "DR-CFG-001"
    CONFIG_NOT_FILE = "DR-CFG-002"
    CONFIG_TOO_LARGE = "DR-CFG-003"
    CONFIG_ENCODING_INVALID = "DR-CFG-004"
    CONFIG_YAML_INVALID = "DR-CFG-005"
    CONFIG_SCHEMA_INVALID = "DR-CFG-006"
    CONFIG_READ_FAILED = "DR-CFG-007"
    CONFIG_UNSUPPORTED_MODE = "DR-CFG-008"

    INPUT_NOT_FOUND = "DR-IN-001"
    INPUT_NOT_FILE = "DR-IN-002"
    INPUT_UNSUPPORTED_FORMAT = "DR-IN-003"
    INPUT_FILE_TOO_LARGE = "DR-IN-004"
    INPUT_REMOTE_PATH = "DR-IN-005"
    INPUT_SYMLINK = "DR-IN-006"
    INPUT_ENCODING_CONFIRMATION_REQUIRED = "DR-IN-007"
    INPUT_ENCODING_INVALID = "DR-IN-008"
    INPUT_DELIMITER_INVALID = "DR-IN-009"
    INPUT_CSV_MALFORMED = "DR-IN-010"
    INPUT_EMPTY = "DR-IN-011"
    INPUT_COLUMNS_EXCEEDED = "DR-IN-012"
    INPUT_ROWS_EXCEEDED = "DR-IN-013"
    INPUT_DUPLICATE_COLUMNS = "DR-IN-014"
    INPUT_XLSX_SHEET_REQUIRED = "DR-IN-015"
    INPUT_XLSX_SHEET_NOT_FOUND = "DR-IN-016"
    INPUT_XLSX_INVALID = "DR-IN-017"
    INPUT_XLSX_UNSAFE_ARCHIVE = "DR-IN-018"
    INPUT_XLSX_ENCRYPTED = "DR-IN-019"
    INPUT_ROLE_MISMATCH = "DR-IN-020"
    INPUT_TARGET_MISSING = "DR-IN-021"
    INPUT_READ_FAILED = "DR-IN-022"
    INPUT_CHANGED_DURING_READ = "DR-IN-023"
    INPUT_XLSX_EXTERNAL_LINKS = "DR-IN-024"

    PROFILE_FAILED = "DR-PR-001"
    RULE_EXECUTION_FAILED = "DR-RL-001"
    TOO_MANY_RULE_FAILURES = "DR-RL-002"
    OUTPUT_PATH_INVALID = "DR-OUT-001"
    OUTPUT_ALREADY_EXISTS = "DR-OUT-002"
    REPORT_RENDER_FAILED = "DR-RPT-001"
    XLSX_EXPORT_FAILED = "DR-RPT-002"
    JSON_EXPORT_FAILED = "DR-RPT-003"
    BASELINE_INVALID = "DR-CMP-001"
    COMPARISON_FAILED = "DR-CMP-002"

    INTERNAL_ERROR = "DR-SYS-001"


class ExitCode(IntEnum):
    """Stable CLI exit codes for implemented commands."""

    SUCCESS = 0
    USAGE = 2
    CONFIG_ERROR = 3
    INPUT_ERROR = 4
    INTERNAL_ERROR = 10


class ErrorDetail(BaseModel):
    """A sanitized validation detail without the rejected input value."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    location: list[str | int] = Field(default_factory=list)
    error_type: str
    message: str


class StructuredError(BaseModel):
    """Machine-readable error safe for CLI JSON and manifests."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: ErrorCode
    message: str
    suggestion: str
    details: list[ErrorDetail] = Field(default_factory=list)
    context: dict[str, SafeContextValue] = Field(default_factory=dict)
    category: str = "internal"
    technical_message: str = ""
    recoverable: bool = False
    suggested_actions: list[str] = Field(default_factory=list)
    cause_type: str | None = None
    trace_id: str | None = None

    @computed_field
    def error_code(self) -> str:
        """Specification-compatible error code field."""

        return self.code.value

    @computed_field
    def user_message(self) -> str:
        """Specification-compatible user-facing message field."""

        return self.message

    @computed_field
    def context_safe(self) -> dict[str, SafeContextValue]:
        """Specification-compatible sanitized context field."""

        return self.context


class DataReadyError(Exception):
    """Base expected error carrying only sanitized, structured context."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        suggestion: str,
        *,
        details: list[ErrorDetail] | None = None,
        context: dict[str, SafeContextValue] | None = None,
        category: str | None = None,
        technical_message: str = "",
        recoverable: bool = False,
        cause_type: str | None = None,
        trace_id: str | None = None,
    ) -> None:
        self.structured = StructuredError(
            code=code,
            message=message,
            suggestion=suggestion,
            details=details or [],
            context=context or {},
            category=category or code.value.split("-")[1].lower(),
            technical_message=technical_message,
            recoverable=recoverable,
            suggested_actions=[suggestion],
            cause_type=cause_type,
            trace_id=trace_id,
        )
        super().__init__(f"{code}: {message}")

    @property
    def code(self) -> ErrorCode:
        """Return the stable error code."""

        return self.structured.code

    @property
    def exit_code(self) -> ExitCode:
        """Map the error family to a stable CLI exit code."""

        if self.code.value.startswith("DR-CFG-"):
            return ExitCode.CONFIG_ERROR
        if self.code.value.startswith("DR-IN-"):
            return ExitCode.INPUT_ERROR
        return ExitCode.INTERNAL_ERROR

    def to_structured_error(self) -> StructuredError:
        """Return the immutable public error representation."""

        return self.structured
