"""Safe logger contract tests."""

from __future__ import annotations

import io
import json

import pytest

from dataready.logging import configure_logging


def test_logger_writes_only_whitelisted_metadata() -> None:
    stream = io.StringIO()
    logger = configure_logging(stream=stream)

    logger.event("preflight.complete", filename="sample.csv", rows=2, columns=3)

    payload = json.loads(stream.getvalue())
    assert payload["event"] == "preflight.complete"
    assert payload["filename"] == "sample.csv"
    assert payload["rows"] == 2


def test_logger_rejects_cell_value_field_without_writing() -> None:
    stream = io.StringIO()
    logger = configure_logging(stream=stream)
    secret = "RAW-CELL-VALUE-MUST-NOT-LEAK"

    with pytest.raises(ValueError, match="cell_value"):
        logger.event("preflight.failed", cell_value=secret)

    assert secret not in stream.getvalue()
    assert stream.getvalue() == ""


def test_logger_rejects_free_form_event() -> None:
    logger = configure_logging(stream=io.StringIO())

    with pytest.raises(ValueError, match="event"):
        logger.event("Value from a spreadsheet")
