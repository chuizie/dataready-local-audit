"""Shared synthetic fixtures for DataReady phase 0/1 tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml


@pytest.fixture
def csv_path(tmp_path: Path) -> Path:
    path = tmp_path / "sample.csv"
    path.write_text("id,feature,target\n1,10,yes\n2,20,no\n", encoding="utf-8")
    return path


def project_payload(data_path: str | Path) -> dict[str, Any]:
    """Return a minimal valid single-dataset project mapping."""

    return {
        "schema_version": "1.0",
        "project_name": "synthetic-test",
        "project_slug": "synthetic-test",
        "task_type": "classification",
        "dataset_mode": "single",
        "scan_mode": "standard",
        "datasets": {
            "primary": {
                "role": "primary",
                "path": str(data_path),
                "format": "csv",
                "encoding": "utf-8",
                "delimiter": ",",
            }
        },
        "column_roles": {"target": "target", "ids": ["id"]},
    }


def write_yaml(path: Path, payload: object) -> Path:
    path.write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return path
