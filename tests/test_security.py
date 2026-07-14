"""Local path boundary tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from dataready.errors import DataReadyError, ErrorCode
from dataready.models import DatasetFormat
from dataready.security import resolve_input_path, sanitize_filename


def test_remote_url_is_rejected() -> None:
    with pytest.raises(DataReadyError) as captured:
        resolve_input_path("https://example.invalid/data.csv")

    assert captured.value.code is ErrorCode.INPUT_REMOTE_PATH


def test_missing_input_has_stable_error(tmp_path: Path) -> None:
    with pytest.raises(DataReadyError) as captured:
        resolve_input_path(tmp_path / "missing.csv")

    assert captured.value.code is ErrorCode.INPUT_NOT_FOUND


def test_unsupported_extension_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "legacy.xls"
    path.write_bytes(b"not-an-xls")

    with pytest.raises(DataReadyError) as captured:
        resolve_input_path(path)

    assert captured.value.code is ErrorCode.INPUT_UNSUPPORTED_FORMAT


def test_directory_is_rejected(tmp_path: Path) -> None:
    directory = tmp_path / "folder.csv"
    directory.mkdir()

    with pytest.raises(DataReadyError) as captured:
        resolve_input_path(directory)

    assert captured.value.code is ErrorCode.INPUT_NOT_FILE


def test_expected_format_must_match_suffix(csv_path: Path) -> None:
    with pytest.raises(DataReadyError) as captured:
        resolve_input_path(csv_path, expected_format=DatasetFormat.XLSX)

    assert captured.value.code is ErrorCode.INPUT_UNSUPPORTED_FORMAT


def test_relative_path_is_resolved_from_config_directory(csv_path: Path) -> None:
    resolved = resolve_input_path(csv_path.name, base_dir=csv_path.parent)

    assert resolved.path == csv_path.resolve()
    assert resolved.format is DatasetFormat.CSV


def test_symlink_is_rejected(tmp_path: Path, csv_path: Path) -> None:
    link = tmp_path / "linked.csv"
    try:
        os.symlink(csv_path, link)
    except OSError:
        pytest.skip("当前 Windows 权限不允许创建符号链接")

    with pytest.raises(DataReadyError) as captured:
        resolve_input_path(link)

    assert captured.value.code is ErrorCode.INPUT_SYMLINK


def test_filename_sanitization_removes_controls() -> None:
    assert sanitize_filename("folder/name\n.csv") == "name_.csv"
