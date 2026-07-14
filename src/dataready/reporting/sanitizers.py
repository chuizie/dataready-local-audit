"""Output sanitizers shared by spreadsheet and text renderers."""

from __future__ import annotations

import json
from typing import Any

FORMULA_PREFIXES = ("=", "+", "-", "@")
MAX_CELL_LENGTH = 32_000


def spreadsheet_cell(value: Any) -> str | int | float | bool | None:
    """Convert values to bounded XLSX-safe scalars and prevent formula injection."""

    if value is None or isinstance(value, (int, float, bool)):
        return value
    if isinstance(value, (dict, list, tuple, set)):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    else:
        text = str(value)
    text = text.replace("\x00", "")[:MAX_CELL_LENGTH]
    if text.startswith(FORMULA_PREFIXES):
        text = "'" + text
    return text
