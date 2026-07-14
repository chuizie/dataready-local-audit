"""Project-level dataset and column-role contract tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from dataready.config import load_project_config
from dataready.errors import DataReadyError, ErrorCode
from dataready.preflight import inspect_project
from tests.conftest import project_payload, write_yaml


def test_target_must_exist_in_primary(tmp_path: Path) -> None:
    data = tmp_path / "data.csv"
    data.write_text("id,feature\n1,10\n", encoding="utf-8")
    config_path = write_yaml(tmp_path / "config.yaml", project_payload(data.name))

    with pytest.raises(DataReadyError) as captured:
        inspect_project(load_project_config(config_path))

    assert captured.value.code is ErrorCode.INPUT_TARGET_MISSING


def test_configured_role_column_must_exist(tmp_path: Path) -> None:
    data = tmp_path / "data.csv"
    data.write_text("feature,target\n10,yes\n", encoding="utf-8")
    config_path = write_yaml(tmp_path / "config.yaml", project_payload(data.name))

    with pytest.raises(DataReadyError) as captured:
        inspect_project(load_project_config(config_path))

    assert captured.value.code is ErrorCode.INPUT_ROLE_MISMATCH


def _train_test_payload(train: Path, test: Path) -> dict[str, Any]:
    payload = project_payload(train.name)
    payload["dataset_mode"] = "train_test"
    payload["datasets"] = {
        "train": {
            "role": "train",
            "path": train.name,
            "format": "csv",
            "encoding": "utf-8",
            "delimiter": ",",
        },
        "test": {
            "role": "test",
            "path": test.name,
            "format": "csv",
            "encoding": "utf-8",
            "delimiter": ",",
        },
    }
    return payload


def test_test_target_is_optional_and_schema_difference_is_reported(tmp_path: Path) -> None:
    train = tmp_path / "train.csv"
    test = tmp_path / "test.csv"
    train.write_text("id,feature,target\n1,10,yes\n", encoding="utf-8")
    test.write_text("id,other\n2,20\n", encoding="utf-8")
    config_path = write_yaml(tmp_path / "config.yaml", _train_test_payload(train, test))

    report = inspect_project(load_project_config(config_path))

    assert len(report.results) == 2
    assert any("特征表头不一致" in warning for warning in report.warnings)


def test_shared_role_columns_are_required_in_test(tmp_path: Path) -> None:
    train = tmp_path / "train.csv"
    test = tmp_path / "test.csv"
    train.write_text("id,feature,target\n1,10,yes\n", encoding="utf-8")
    test.write_text("feature\n20\n", encoding="utf-8")
    config_path = write_yaml(tmp_path / "config.yaml", _train_test_payload(train, test))

    with pytest.raises(DataReadyError) as captured:
        inspect_project(load_project_config(config_path))

    assert captured.value.code is ErrorCode.INPUT_ROLE_MISMATCH
