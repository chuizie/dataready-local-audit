"""CLI integration tests for implemented commands."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from dataready.cli import app
from tests.conftest import project_payload, write_yaml

runner = CliRunner()


def test_help_lists_complete_command_surface() -> None:
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    assert "validate-config" in result.stdout
    assert "inspect" in result.stdout
    for command in ("init", "scan", "rescan", "rules", "report", "serve"):
        assert command in result.stdout


def test_version_command_and_option() -> None:
    command = runner.invoke(app, ["version"])
    option = runner.invoke(app, ["--version"])

    assert command.exit_code == 0
    assert command.stdout.strip() == "DataReady 1.0.0"
    assert option.exit_code == 0
    assert option.stdout.strip() == "DataReady 1.0.0"


def test_version_json() -> None:
    result = runner.invoke(app, ["version", "--json"])

    assert result.exit_code == 0
    assert json.loads(result.stdout)["version"] == "1.0.0"


def test_validate_config_json(tmp_path: Path, csv_path: Path) -> None:
    config_path = write_yaml(tmp_path / "config.yaml", project_payload(csv_path.name))

    result = runner.invoke(app, ["validate-config", "--config", str(config_path), "--json"])

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["dataset_mode"] == "single"


def test_validate_config_human_output_includes_deep_warning(
    tmp_path: Path,
    csv_path: Path,
) -> None:
    payload = project_payload(csv_path.name)
    payload["scan_mode"] = "deep"
    config_path = write_yaml(tmp_path / "config.yaml", payload)

    result = runner.invoke(app, ["validate-config", "--config", str(config_path)])

    assert result.exit_code == 0
    assert "配置有效" in result.stdout
    assert "deep 扫描尚未实现" in result.stdout


def test_inspect_config_json(tmp_path: Path, csv_path: Path) -> None:
    config_path = write_yaml(tmp_path / "config.yaml", project_payload(csv_path.name))

    result = runner.invoke(app, ["inspect", "--config", str(config_path), "--json"])

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    inspected = payload["inspection"]["results"][0]
    assert inspected["rows"] == 2
    assert inspected["columns"] == 3
    assert inspected["sha256"]


def test_direct_inspect_human_output(csv_path: Path) -> None:
    result = runner.invoke(app, ["inspect", str(csv_path)])

    assert result.exit_code == 0
    assert "2 行 x 3 列" in result.stdout
    assert "列名：id, feature, target" in result.stdout
    assert "不生成正式 readiness" in result.stdout


def test_invalid_config_json_has_stable_exit_and_no_raw_value(tmp_path: Path) -> None:
    secret = "RAW-CELL-VALUE-MUST-NOT-LEAK"
    config_path = write_yaml(tmp_path / "invalid.yaml", {"unexpected": secret})

    result = runner.invoke(app, ["validate-config", "--config", str(config_path), "--json"])

    assert result.exit_code == 2
    assert secret not in result.output
    payload = json.loads(result.output)
    assert payload["error"]["code"] == "DR-CFG-006"


def test_invalid_config_human_output_shows_field_location(tmp_path: Path) -> None:
    config_path = write_yaml(tmp_path / "invalid.yaml", {"unexpected": True})

    result = runner.invoke(app, ["validate-config", "--config", str(config_path)])

    assert result.exit_code == 2
    assert "DR-CFG-006" in result.output
    assert "unexpected" in result.output
    assert "建议：" in result.output


def test_unexpected_cli_failure_is_structured(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def crash(_: Path) -> None:
        raise RuntimeError("internal detail must not be exposed")

    monkeypatch.setattr("dataready.cli.load_project_config", crash)
    result = runner.invoke(
        app,
        ["validate-config", "--config", str(tmp_path / "any.yaml"), "--json"],
    )

    assert result.exit_code == 4
    assert "internal detail" not in result.output
    assert json.loads(result.output)["error"]["code"] == "DR-SYS-001"


def test_direct_inspect_requires_exactly_one_source(csv_path: Path) -> None:
    missing = runner.invoke(app, ["inspect", "--json"])
    both = runner.invoke(
        app,
        ["inspect", str(csv_path), "--config", str(csv_path), "--json"],
    )

    assert missing.exit_code == 3
    assert both.exit_code == 3
