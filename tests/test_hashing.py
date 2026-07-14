"""File hashing tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from dataready.hashing import sha256_file


def test_sha256_file_known_value(tmp_path: Path) -> None:
    path = tmp_path / "value.bin"
    path.write_bytes(b"abc")

    assert sha256_file(path, chunk_bytes=1) == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_sha256_rejects_invalid_chunk_size(tmp_path: Path) -> None:
    path = tmp_path / "value.bin"
    path.write_bytes(b"abc")

    with pytest.raises(ValueError, match="chunk_bytes"):
        sha256_file(path, chunk_bytes=0)
