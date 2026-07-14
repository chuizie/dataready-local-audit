"""End-to-end scan artifact and secure report rendering tests."""

from __future__ import annotations

import json
from pathlib import Path

from openpyxl import load_workbook

from dataready.application import scan_project
from dataready.reporting import render_scan_product, spreadsheet_cell
from tests.conftest import project_payload, write_yaml


def test_render_complete_offline_report_without_raw_sensitive_values(tmp_path: Path) -> None:
    data = tmp_path / "sensitive.csv"
    rows = [f"ID-{index},1380012{index:04d},{index % 2},{index % 2}" for index in range(120)]
    data.write_text(
        "id,phone,target_copy,target\n" + "\n".join(rows),
        encoding="utf-8",
    )
    payload = project_payload(data.name)
    payload["project_name"] = "=FORMULA 项目"
    payload["project_slug"] = "formula-project"
    payload["output_dir"] = "reports"
    config_path = write_yaml(tmp_path / "config.yaml", payload)

    product = scan_project(config_path)
    output = render_scan_product(product)

    expected = {
        "report.html",
        "report.json",
        "findings.xlsx",
        "summary.txt",
        "config.snapshot.yaml",
        "manifest.json",
    }
    assert expected <= {item.name for item in output.iterdir()}
    assert (output / "logs" / "run.log").is_file()
    assert (output / "charts").is_dir()
    assert (output / "assets").is_dir()

    html = (output / "report.html").read_text(encoding="utf-8")
    report_json = (output / "report.json").read_text(encoding="utf-8")
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert "DataReady 建模前数据体检" in html
    lowered_html = html.lower()
    assert '<script src="http' not in lowered_html
    assert '<link href="http' not in lowered_html
    assert "13800120000" not in html
    assert "13800120000" not in report_json
    assert str(data.resolve()) not in report_json
    assert manifest["security"]["absolute_input_paths_saved"] is False
    assert manifest["security"]["raw_rows_saved"] is False

    workbook = load_workbook(output / "findings.xlsx", read_only=True, data_only=False)
    assert workbook.sheetnames == [
        "Summary",
        "Findings",
        "Actions",
        "Rule_Execution",
        "Dataset_Profiles",
        "Suppressions",
    ]
    assert workbook["Summary"]["B2"].value == "'=FORMULA 项目"
    workbook.close()


def test_spreadsheet_formula_prefixes_are_neutralized() -> None:
    assert spreadsheet_cell("=1+1") == "'=1+1"
    assert spreadsheet_cell("+cmd") == "'+cmd"
    assert spreadsheet_cell("-2") == "'-2"
    assert spreadsheet_cell("@sum") == "'@sum"
    assert spreadsheet_cell("normal") == "normal"


def test_html_user_strings_are_escaped(tmp_path: Path) -> None:
    data = tmp_path / "injection.csv"
    unsafe_column = '<script>alert("column")</script>'
    data.write_text(
        f'id,{unsafe_column},target\nS-1,"<img src=x onerror=alert(1)>",0\n'
        f'S-2,"<img src=x onerror=alert(1)>",1\n',
        encoding="utf-8",
    )
    payload = project_payload(data.name)
    payload["output_dir"] = "output"
    config_path = write_yaml(tmp_path / "config.yaml", payload)

    output = render_scan_product(scan_project(config_path, include_charts=False))
    html = (output / "report.html").read_text(encoding="utf-8")

    assert unsafe_column not in html
    assert "<img src=x onerror=alert(1)>" not in html
    assert "&lt;script&gt;" in html
