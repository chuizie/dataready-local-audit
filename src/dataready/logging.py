"""Structured logging that accepts metadata only, never cell values."""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import IO, Final

SAFE_LOG_FIELDS: Final = frozenset(
    {
        "code",
        "command",
        "columns",
        "dataset_role",
        "duration_ms",
        "filename",
        "format",
        "rows",
        "rule_id",
        "run_id",
        "sheet_name",
        "size_bytes",
        "status",
    }
)
EVENT_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_.-]{0,79}$")
LogValue = str | int | float | bool | None


class SafeJsonFormatter(logging.Formatter):
    """Render only the fixed event name and explicitly whitelisted metadata."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, LogValue] = {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "event": str(getattr(record, "event", "dataready.event")),
        }
        fields = getattr(record, "safe_fields", {})
        if isinstance(fields, dict):
            payload.update(fields)
        return json.dumps(payload, ensure_ascii=False, sort_keys=True)


class SafeLogger:
    """Small logging facade that rejects free-form fields and messages."""

    def __init__(self, logger: logging.Logger) -> None:
        self._logger = logger

    def event(
        self,
        event: str,
        *,
        level: int = logging.INFO,
        **fields: LogValue,
    ) -> None:
        """Log one metadata-only event."""

        if not EVENT_PATTERN.fullmatch(event):
            raise ValueError("日志 event 必须是固定的小写标识符")
        unknown = set(fields).difference(SAFE_LOG_FIELDS)
        if unknown:
            names = ", ".join(sorted(unknown))
            raise ValueError(f"不允许写入日志字段: {names}")
        self._logger.log(
            level,
            event,
            extra={"event": event, "safe_fields": dict(fields)},
        )


def configure_logging(
    *,
    stream: IO[str] | None = None,
    level: int = logging.INFO,
) -> SafeLogger:
    """Create an isolated DataReady logger with a safe JSON formatter."""

    logger = logging.getLogger("dataready")
    logger.handlers.clear()
    logger.setLevel(level)
    logger.propagate = False
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(SafeJsonFormatter())
    logger.addHandler(handler)
    return SafeLogger(logger)
