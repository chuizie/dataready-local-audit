"""Stable fingerprint comparison and rescan artifact tests."""

from __future__ import annotations

import json
from pathlib import Path

from dataready.application import rescan_project, scan_project
from dataready.models import ComparisonStatus
from dataready.reporting import render_scan_product
from tests.conftest import project_payload, write_yaml


def test_rescan_marks_fixed_target_missing_finding_resolved(tmp_path: Path) -> None:
    baseline_data = tmp_path / "baseline.csv"
    baseline_rows = [
        f"ID-{index},{index},{'' if index < 25 else index % 2}" for index in range(100)
    ]
    baseline_data.write_text(
        "id,value,target\n" + "\n".join(baseline_rows),
        encoding="utf-8",
    )
    baseline_payload = project_payload(baseline_data.name)
    baseline_payload["scan_mode"] = "quick"
    baseline_payload["output_dir"] = str(tmp_path / "reports")
    baseline_config = write_yaml(tmp_path / "baseline.yaml", baseline_payload)
    baseline_output = render_scan_product(scan_project(baseline_config))

    candidate_data = tmp_path / "candidate.csv"
    candidate_data.write_text(
        "id,value,target\n" + "\n".join(f"ID-{index},{index},{index % 2}" for index in range(100)),
        encoding="utf-8",
    )
    candidate_payload = project_payload(candidate_data.name)
    candidate_payload["scan_mode"] = "quick"
    candidate_payload["output_dir"] = str(tmp_path / "reports")
    candidate_config = write_yaml(tmp_path / "candidate.yaml", candidate_payload)

    product = rescan_project(
        baseline_output,
        config_path=candidate_config,
        output_dir=tmp_path / "reports",
    )
    output = render_scan_product(product)

    comparison = product.report.comparison
    assert comparison is not None
    resolved = [
        item
        for item in comparison.findings
        if item.status is ComparisonStatus.RESOLVED
        and item.baseline is not None
        and item.baseline.rule_id == "DR-TG-004"
    ]
    assert resolved
    assert comparison.counts_by_status[ComparisonStatus.RESOLVED] >= 1
    assert (output / "comparison.json").is_file()
    assert (output / "comparison.html").is_file()
    payload = json.loads((output / "comparison.json").read_text(encoding="utf-8"))
    assert payload["baseline_run_id"] == comparison.baseline_run_id
