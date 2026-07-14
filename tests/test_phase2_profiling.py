"""Stage 2 loading, semantic profile and stable sampling tests."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from openpyxl import Workbook

from dataready.config import load_project_config
from dataready.hashing import sha256_file
from dataready.ingestion import load_datasets
from dataready.models import DatasetRole, ProjectConfig, SemanticType
from dataready.preflight import inspect_project
from dataready.profiling import DatasetProfiler, StableSampler
from tests.conftest import project_payload, write_yaml


def _load_and_profile(config_path: Path):
    loaded_config = load_project_config(config_path)
    inspection = inspect_project(loaded_config)
    datasets = load_datasets(loaded_config, inspection)
    profiles = DatasetProfiler().build(datasets, loaded_config.config)
    return loaded_config, inspection, datasets, profiles


def test_csv_loader_and_clean_profile_are_deterministic(tmp_path: Path) -> None:
    data = tmp_path / "clean.csv"
    data.write_text(
        "id,age,city,target\nA1,20,北京,yes\nA2,30,上海,no\nA3,40,北京,yes\n",
        encoding="utf-8",
    )
    config_path = write_yaml(tmp_path / "config.yaml", project_payload(data.name))
    payload = project_payload(data.name)
    payload["column_roles"] = {"target": "target", "ids": ["id"]}
    config_path = write_yaml(config_path, payload)
    before = sha256_file(data)

    _, _, datasets, first = _load_and_profile(config_path)
    _, _, _, second = _load_and_profile(config_path)

    profile = first.profiles[DatasetRole.PRIMARY]
    assert datasets[DatasetRole.PRIMARY].frame.shape == (3, 4)
    assert profile.rows == 3
    assert profile.column_profiles["age"].inferred_type is SemanticType.INTEGER
    assert profile.column_profiles["city"].inferred_type is SemanticType.CATEGORICAL
    assert first.model_dump(mode="json") == second.model_dump(mode="json")
    assert sha256_file(data) == before


def test_xlsx_loader_uses_only_selected_sheet(tmp_path: Path) -> None:
    path = tmp_path / "book.xlsx"
    workbook = Workbook()
    selected = workbook.active
    selected.title = "数据"
    selected.append(["id", "feature", "target"])
    selected.append([1, 10, "yes"])
    other = workbook.create_sheet("不读取")
    other.append(["secret"])
    other.append(["not part of the model table"])
    workbook.save(path)
    workbook.close()
    payload = project_payload(path.name)
    payload["datasets"]["primary"] = {
        "role": "primary",
        "path": path.name,
        "format": "xlsx",
        "sheet_name": "数据",
    }
    config_path = write_yaml(tmp_path / "config.yaml", payload)

    _, _, datasets, profiles = _load_and_profile(config_path)

    frame = datasets[DatasetRole.PRIMARY].frame
    assert frame.columns.tolist() == ["id", "feature", "target"]
    assert profiles.profiles[DatasetRole.PRIMARY].rows == 1


def test_mixed_age_values_preserve_parse_evidence(tmp_path: Path) -> None:
    data = tmp_path / "mixed.csv"
    rows = [f"{index},{20 + index % 40},{'yes' if index % 2 else 'no'}" for index in range(98)]
    rows.extend(["98,unknown,yes", "99,2026-01-01,no"])
    data.write_text("id,age,target\n" + "\n".join(rows) + "\n", encoding="utf-8")
    config_path = write_yaml(tmp_path / "config.yaml", project_payload(data.name))

    _, _, _, bundle = _load_and_profile(config_path)

    age = bundle.profiles[DatasetRole.PRIMARY].column_profiles["age"]
    assert age.inferred_type is SemanticType.NUMERIC_TEXT
    assert 0.95 <= age.parse_rates["numeric"] < 1.0


def test_sensitive_candidates_are_masked(tmp_path: Path) -> None:
    data = tmp_path / "sensitive.csv"
    data.write_text(
        "id,phone,email,id_card,target\n"
        "A1,13800123456,jane@example.com,370101199001011234,yes\n"
        "A2,13900123457,john@example.com,370101199001011235,no\n",
        encoding="utf-8",
    )
    config_path = write_yaml(tmp_path / "config.yaml", project_payload(data.name))

    _, _, _, bundle = _load_and_profile(config_path)

    columns = bundle.profiles[DatasetRole.PRIMARY].column_profiles
    assert columns["phone"].sensitive_kind == "phone"
    assert columns["email"].sensitive_kind == "email"
    assert columns["id_card"].sensitive_kind == "id_card"
    rendered = bundle.model_dump_json()
    assert "13800123456" not in rendered
    assert "jane@example.com" not in rendered
    assert "138****3456" in rendered


def test_stable_sampler_uses_ids_and_row_positions() -> None:
    frame = pd.DataFrame({"id": [f"ID-{index}" for index in range(100)], "value": range(100)})
    sampler = StableSampler(42)

    with_ids_a = sampler.sample_indices(frame, count=10, file_hash="a" * 64, id_columns=["id"])
    with_ids_b = sampler.sample_indices(frame, count=10, file_hash="a" * 64, id_columns=["id"])
    without_ids_a = sampler.sample_indices(frame, count=10, file_hash="b" * 64)
    without_ids_b = sampler.sample_indices(frame, count=10, file_hash="b" * 64)

    assert with_ids_a.tolist() == with_ids_b.tolist()
    assert without_ids_a.tolist() == without_ids_b.tolist()
    assert len(set(with_ids_a)) == 10


def test_large_profile_records_stable_sampling_limitation(tmp_path: Path) -> None:
    data = tmp_path / "sampled.csv"
    data.write_text(
        "id,value,target\n" + "\n".join(f"{i},{i * 2},{i % 2}" for i in range(20)) + "\n",
        encoding="utf-8",
    )
    payload = project_payload(data.name)
    payload["limits"] = {"max_stat_rows": 5}
    config_path = write_yaml(tmp_path / "config.yaml", payload)

    _, _, _, bundle = _load_and_profile(config_path)

    profile = bundle.profiles[DatasetRole.PRIMARY]
    assert profile.statistics_sampled is True
    assert profile.statistics_sample_rows == 5
    assert bundle.limitations


def test_profile_config_can_be_built_without_files() -> None:
    config = ProjectConfig.model_validate(project_payload("future.csv"))

    assert config.random_seed == 42
    assert config.limits.max_numeric_columns_for_pairwise == 50
