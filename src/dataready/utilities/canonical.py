"""Canonical JSON and SHA-256 helpers for reproducible contracts."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_json(value: Any) -> str:
    """Serialize JSON-compatible data with deterministic ordering and separators."""

    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def canonical_hash(value: Any) -> str:
    """Return SHA-256 for canonical JSON."""

    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()
