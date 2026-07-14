"""Safe YAML loader tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from dataready.config import load_project_config
from dataready.errors import DataReadyError, ErrorCode
from tests.conftest import project_payload, write_yaml


def test_load_valid_utf8_config(tmp_path: Path, csv_path: Path) -> None:
    config_path = write_yaml(tmp_path / "dataready.yaml", project_payload(csv_path.name))

    loaded = load_project_config(config_path)

    assert loaded.config.project_name == "synthetic-test"
    assert loaded.base_dir == tmp_path
    assert loaded.config.datasets.primary is not None
    assert loaded.config.datasets.primary.path == Path(csv_path.name)


def test_schema_error_omits_rejected_value(tmp_path: Path, csv_path: Path) -> None:
    payload = project_payload(csv_path)
    secret = "RAW-CELL-VALUE-MUST-NOT-LEAK"
    payload["unexpected"] = secret
    config_path = write_yaml(tmp_path / "invalid.yaml", payload)

    with pytest.raises(DataReadyError) as captured:
        load_project_config(config_path)

    error = captured.value.to_structured_error()
    assert error.code is ErrorCode.CONFIG_SCHEMA_INVALID
    assert secret not in error.model_dump_json()
    assert any(detail.location == ["unexpected"] for detail in error.details)


def test_yaml_syntax_error_has_location_without_content(tmp_path: Path) -> None:
    config_path = tmp_path / "broken.yaml"
    config_path.write_text("project_name: [unterminated\n", encoding="utf-8")

    with pytest.raises(DataReadyError) as captured:
        load_project_config(config_path)

    error = captured.value.to_structured_error()
    assert error.code is ErrorCode.CONFIG_YAML_INVALID
    assert isinstance(error.context["line"], int)


def test_non_utf8_config_is_rejected(tmp_path: Path) -> None:
    config_path = tmp_path / "legacy.yaml"
    config_path.write_bytes("项目: 测试".encode("gb18030"))

    with pytest.raises(DataReadyError) as captured:
        load_project_config(config_path)

    assert captured.value.code is ErrorCode.CONFIG_ENCODING_INVALID


def test_config_size_limit_is_checked_before_parse(tmp_path: Path) -> None:
    config_path = tmp_path / "huge.yaml"
    with config_path.open("wb") as handle:
        handle.seek(1_048_576)
        handle.write(b"x")

    with pytest.raises(DataReadyError) as captured:
        load_project_config(config_path)

    assert captured.value.code is ErrorCode.CONFIG_TOO_LARGE


def test_config_root_must_be_mapping(tmp_path: Path) -> None:
    config_path = write_yaml(tmp_path / "list.yaml", ["not", "a", "mapping"])

    with pytest.raises(DataReadyError) as captured:
        load_project_config(config_path)

    assert captured.value.code is ErrorCode.CONFIG_SCHEMA_INVALID


def test_missing_config_has_stable_error(tmp_path: Path) -> None:
    with pytest.raises(DataReadyError) as captured:
        load_project_config(tmp_path / "missing.yaml")

    assert captured.value.code is ErrorCode.CONFIG_NOT_FOUND
