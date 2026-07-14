"""Deterministic streaming file hashes."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Final

DEFAULT_HASH_CHUNK_BYTES: Final = 1024 * 1024


def sha256_file(path: Path, *, chunk_bytes: int = DEFAULT_HASH_CHUNK_BYTES) -> str:
    """Return a SHA-256 digest without loading the complete file into memory."""

    if chunk_bytes <= 0:
        raise ValueError("chunk_bytes 必须大于 0")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_bytes), b""):
            digest.update(chunk)
    return digest.hexdigest()
