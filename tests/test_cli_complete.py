"""Complete CLI surface tests added for the production MVP."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from dataready.cli import app
from tests.conftest import project_payload, write_yaml

runner = CliRunner()


def test_init_creates_only_expected_templates_and_refuses_overwrite(tmp_path: Path) -> None:
    project = tmp_path / "project"

    first = runner.invoke(app, ["init", "--dir", str(project)])
    second = runner.invoke(app, ["init", "--dir", str(project)])

    assert first.exit_code == 0
    assert {item.name for item in project.iterdir()} == {
        "dataready.yaml",
        "README_INPUT.md",
        ".gitignore",
    }
    assert second.exit_code == 2


def test_rules_list_and_show_publish_68_p0_rules() -> None:
    listed = runner.invoke(app, ["rules", "list", "--json"])
    shown = runner.invoke(app, ["rules", "show", "DR-TG-004", "--json"])

    assert listed.exit_code == 0
    assert len(json.loads(listed.stdout)["rules"]) == 68
    assert shown.exit_code == 0
    assert json.loads(shown.stdout)["rule"]["rule_id"] == "DR-TG-004"


def test_scan_generates_report_and_fail_on_still_returns_artifact(tmp_path: Path) -> None:
    data = tmp_path / "constant.csv"
    data.write_text(
        "id,value,target\n" + "\n".join(f"ID-{index},{index},yes" for index in range(120)),
        encoding="utf-8",
    )
    payload = project_payload(data.name)
    payload["scan_mode"] = "quick"
    config_path = write_yaml(tmp_path / "config.yaml", payload)
    output = tmp_path / "reports"

    result = runner.invoke(
        app,
        [
            "scan",
            "--config",
            str(config_path),
            "--output",
            str(output),
            "--no-charts",
            "--fail-on",
            "blocker",
            "--json",
        ],
    )

    assert result.exit_code == 10
    response = json.loads(result.stdout)
    assert response["readiness"] == "fail"
    assert Path(response["report_html"]).is_file()
