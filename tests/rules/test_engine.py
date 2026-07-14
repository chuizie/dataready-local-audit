"""P0 registry, isolated execution, suppression and readiness tests."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from dataready.config import load_project_config
from dataready.ingestion import load_datasets
from dataready.models import (
    FindingStatus,
    Readiness,
    RuleExecutionStatus,
    Severity,
)
from dataready.preflight import inspect_project
from dataready.profiling import DatasetProfiler
from dataready.rules import RuleContext, RuleEngine, build_registry, build_run_summary
from dataready.rules.engine import critical_rule_ids
from tests.conftest import project_payload, write_yaml


def _execute(config_path: Path):
    loaded = load_project_config(config_path)
    inspection = inspect_project(loaded)
    datasets = load_datasets(loaded, inspection)
    profiles = DatasetProfiler().build(datasets, loaded.config)
    context = RuleContext(
        config=loaded.config,
        datasets=datasets,
        profiles=profiles,
        inspection=inspection,
        created_at_utc=datetime(2026, 1, 1, tzinfo=UTC),
    )
    engine = RuleEngine()
    findings, records = engine.execute(context)
    summary = build_run_summary(
        findings,
        records,
        profiles,
        critical_rule_ids=critical_rule_ids(engine.registry),
    )
    return findings, records, summary


def test_registry_has_every_p0_rule_once() -> None:
    registry = build_registry()
    rule_ids = [rule.rule_id for rule in registry.list()]

    assert len(rule_ids) == 68
    assert len(set(rule_ids)) == 68
    assert {"DR-TG-004", "DR-SC-010", "DR-CU-007", "DR-FT-002"} <= set(rule_ids)


def test_target_missing_ratio_is_blocker_and_drives_fail(tmp_path: Path) -> None:
    data = tmp_path / "target_missing.csv"
    rows = [f"ID-{index},{index},{'' if index < 25 else index % 2}" for index in range(100)]
    data.write_text("id,value,target\n" + "\n".join(rows), encoding="utf-8")
    config_path = write_yaml(tmp_path / "config.yaml", project_payload(data.name))

    findings, records, summary = _execute(config_path)

    target = next(item for item in findings if item.rule_id == "DR-TG-004")
    assert target.severity is Severity.BLOCKER
    assert target.affected_ratio == 0.25
    assert summary.readiness is Readiness.FAIL
    assert not [record for record in records if record.status is RuleExecutionStatus.FAILED]


def test_blocker_suppression_is_visible_and_removed_from_readiness(tmp_path: Path) -> None:
    data = tmp_path / "constant.csv"
    rows = [f"ID-{index},{index},yes" for index in range(120)]
    data.write_text("id,value,target\n" + "\n".join(rows), encoding="utf-8")
    payload = project_payload(data.name)
    payload["scan_mode"] = "quick"
    payload["rules"] = {
        "suppressions": [
            {
                "rule_id": "DR-TG-005",
                "dataset_role": "primary",
                "columns": ["target"],
                "reason": "已确认该文件是管道连通性专用单类样本",
            }
        ]
    }
    config_path = write_yaml(tmp_path / "config.yaml", payload)

    findings, _records, summary = _execute(config_path)

    target = next(item for item in findings if item.rule_id == "DR-TG-005")
    assert target.status is FindingStatus.SUPPRESSED
    assert target.suppression_reason
    assert summary.readiness is not Readiness.FAIL


def test_standard_detects_target_copy_leakage(tmp_path: Path) -> None:
    data = tmp_path / "leakage.csv"
    rows = [f"ID-{index},{index % 2},{index % 2}" for index in range(120)]
    data.write_text("id,target_copy,target\n" + "\n".join(rows), encoding="utf-8")
    config_path = write_yaml(tmp_path / "config.yaml", project_payload(data.name))

    findings, _records, summary = _execute(config_path)

    leakage = next(item for item in findings if item.rule_id == "DR-LK-001")
    assert leakage.severity is Severity.BLOCKER
    assert summary.readiness is Readiness.FAIL


def test_quick_skips_standard_cost_rules(tmp_path: Path) -> None:
    data = tmp_path / "quick.csv"
    rows = [f"ID-{index},{index},{index % 2}" for index in range(120)]
    data.write_text("id,value,target\n" + "\n".join(rows), encoding="utf-8")
    payload = project_payload(data.name)
    payload["scan_mode"] = "quick"
    config_path = write_yaml(tmp_path / "config.yaml", payload)

    _findings, records, _summary = _execute(config_path)

    by_id = {record.rule_id: record for record in records}
    assert by_id["DR-SC-010"].status is RuleExecutionStatus.SKIPPED_NOT_APPLICABLE
    assert by_id["DR-LK-001"].status is RuleExecutionStatus.SKIPPED_NOT_APPLICABLE
    assert by_id["DR-FT-001"].status is RuleExecutionStatus.SKIPPED_NOT_APPLICABLE


def test_train_test_exact_overlap_is_blocker(tmp_path: Path) -> None:
    train = tmp_path / "train.csv"
    test = tmp_path / "test.csv"
    train.write_text(
        "id,value,target\n" + "\n".join(f"T-{i},{i},{i % 2}" for i in range(200)),
        encoding="utf-8",
    )
    test.write_text(
        "id,value\n" + "\n".join(f"T-{i},{i}" for i in range(50, 150)),
        encoding="utf-8",
    )
    payload = {
        "schema_version": "1.0",
        "project_name": "overlap-test",
        "project_slug": "overlap-test",
        "task_type": "classification",
        "dataset_mode": "train_test",
        "scan_mode": "quick",
        "datasets": {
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
        },
        "column_roles": {"target": "target", "ids": ["id"]},
        "split": {"strategy": "random", "expected_entity_disjoint": True},
    }
    config_path = write_yaml(tmp_path / "config.yaml", payload)

    findings, _records, summary = _execute(config_path)

    overlap = next(item for item in findings if item.rule_id == "DR-SC-004")
    assert overlap.severity is Severity.BLOCKER
    assert summary.readiness is Readiness.FAIL


def test_all_safe_custom_rule_types_emit_findings(tmp_path: Path) -> None:
    data = tmp_path / "custom.csv"
    rows = []
    for index in range(120):
        value = "" if index == 0 else ("-1" if index == 1 else str(index % 50))
        unique_key = "DUP" if index < 2 else f"KEY-{index:03d}"
        category = "OUTSIDE" if index == 3 else ("A" if index % 2 else "B")
        code = "bad" if index == 4 else f"C-{index:03d}"
        event_date = "2030-01-01" if index == 5 else "2026-06-01"
        rows.append(
            f"ID-{index:03d},{unique_key},{value},{category},{code},{event_date},{index % 2}"
        )
    data.write_text(
        "id,unique_key,value,category,code,event_date,target\n" + "\n".join(rows),
        encoding="utf-8",
    )
    payload = project_payload(data.name)
    payload["scan_mode"] = "quick"
    payload["rules"] = {
        "custom_rules": [
            {
                "id": "CU_REQUIRED",
                "type": "required_column",
                "column": "required_missing",
            },
            {"id": "CU_NOT_NULL", "type": "not_null", "column": "value"},
            {"id": "CU_UNIQUE", "type": "unique", "column": "unique_key"},
            {
                "id": "CU_RANGE",
                "type": "numeric_range",
                "column": "value",
                "min": 0,
                "max": 100,
            },
            {
                "id": "CU_ALLOWED",
                "type": "allowed_values",
                "column": "category",
                "values": ["A", "B"],
            },
            {
                "id": "CU_REGEX",
                "type": "regex",
                "column": "code",
                "pattern": "C-[0-9]{3}",
            },
            {
                "id": "CU_DATE",
                "type": "datetime_range",
                "column": "event_date",
                "start": "2026-01-01",
                "end": "2026-12-31",
            },
        ]
    }
    config_path = write_yaml(tmp_path / "config.yaml", payload)

    findings, _records, _summary = _execute(config_path)
    custom_rule_ids = {item.rule_id for item in findings if item.rule_id.startswith("DR-CU-")}

    assert custom_rule_ids == {f"DR-CU-{index:03d}" for index in range(1, 8)}
