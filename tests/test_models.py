"""Core domain contract tests."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from dataready.models import (
    ColumnRoles,
    DatasetFormat,
    DatasetMode,
    DatasetRole,
    DatasetSpec,
    LimitConfig,
    ProjectConfig,
    RunStatus,
    ScanRun,
    ThresholdConfig,
)
from tests.conftest import project_payload


def test_threshold_override_rejects_unknown_field() -> None:
    payload = project_payload("sample.csv")
    payload["rules"] = {"threshold_overrides": {"DR-MS-002": {"not_a_threshold": 0.5}}}

    with pytest.raises(ValidationError, match="未知阈值字段"):
        ProjectConfig.model_validate(payload)


def test_suppression_expiry_requires_timezone() -> None:
    payload = project_payload("sample.csv")
    payload["rules"] = {
        "suppressions": [
            {
                "rule_id": "DR-MS-002",
                "reason": "accepted for this controlled test",
                "expires_at": "2026-08-01T12:00:00",
            }
        ]
    }

    with pytest.raises(ValidationError, match="必须带时区"):
        ProjectConfig.model_validate(payload)


def test_valid_project_config_uses_central_defaults() -> None:
    config = ProjectConfig.model_validate(project_payload("sample.csv"))

    assert config.dataset_mode is DatasetMode.SINGLE
    assert config.limits.max_file_mib == 50
    assert config.limits.max_rows == 500_000
    assert config.thresholds.high_missing_high_ratio == 0.95


def test_unknown_config_field_is_rejected() -> None:
    payload = project_payload("sample.csv")
    payload["cloud_upload"] = True

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ProjectConfig.model_validate(payload)


def test_xlsx_requires_sheet_name() -> None:
    with pytest.raises(ValidationError, match="sheet_name"):
        DatasetSpec(
            role=DatasetRole.PRIMARY,
            path=Path("sample.xlsx"),
            format=DatasetFormat.XLSX,
        )


def test_single_mode_rejects_train_test_specs() -> None:
    payload = project_payload("sample.csv")
    primary = payload["datasets"].pop("primary")
    primary["role"] = "train"
    payload["datasets"]["train"] = primary
    payload["datasets"]["test"] = {**primary, "role": "test"}

    with pytest.raises(ValidationError, match="single 模式"):
        ProjectConfig.model_validate(payload)


def test_column_roles_cannot_overlap() -> None:
    with pytest.raises(ValidationError, match="同时属于"):
        ColumnRoles(target="target", ids=["target"])


def test_semantic_overrides_cannot_overlap() -> None:
    with pytest.raises(ValidationError, match="同时出现在"):
        ColumnRoles(
            target="target",
            numeric_overrides=["feature"],
            categorical_overrides=["feature"],
        )


def test_group_strategy_requires_group_column() -> None:
    payload = project_payload("sample.csv")
    payload["split"] = {"strategy": "group"}

    with pytest.raises(ValidationError, match="groups"):
        ProjectConfig.model_validate(payload)


def test_threshold_ordering_is_validated() -> None:
    with pytest.raises(ValidationError, match="medium/high"):
        ThresholdConfig(
            high_missing_low_ratio=0.8,
            high_missing_medium_ratio=0.2,
            high_missing_high_ratio=0.9,
        )


def test_limits_reject_zero() -> None:
    with pytest.raises(ValidationError):
        LimitConfig(max_rows=0)


def test_scan_run_rejects_naive_datetime() -> None:
    now = datetime.now(UTC)
    with pytest.raises(ValidationError, match="带时区"):
        ScanRun(
            run_id="run-1",
            schema_version="1.0",
            project_name="test",
            created_at_utc=datetime(2026, 7, 13),
            started_at_utc=now,
            status=RunStatus.CREATED,
            app_version="0.1.0",
            python_version="3.12",
            platform="test",
            config_hash="a" * 64,
        )
