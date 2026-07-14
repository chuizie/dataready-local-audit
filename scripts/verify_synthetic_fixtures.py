"""Verify the deterministic F01-F20 acceptance catalog end to end."""

from __future__ import annotations

import argparse
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook

from dataready.application import rescan_project, scan_project
from dataready.errors import DataReadyError, ErrorCode
from dataready.models import ComparisonStatus, Readiness, Severity
from dataready.reporting import render_scan_product
from scripts.generate_synthetic_fixtures import generate


@dataclass(frozen=True, slots=True)
class ScenarioExpectation:
    directory: str
    any_rule_ids: frozenset[str] = frozenset()
    required_rule_ids: frozenset[str] = frozenset()
    no_blocker_or_high: bool = False


EXPECTATIONS = (
    ScenarioExpectation("F01_clean_classification", no_blocker_or_high=True),
    ScenarioExpectation("F02_target_missing", required_rule_ids=frozenset({"DR-TG-004"})),
    ScenarioExpectation("F03_target_constant", required_rule_ids=frozenset({"DR-TG-005"})),
    ScenarioExpectation("F04_exact_duplicate", required_rule_ids=frozenset({"DR-DP-001"})),
    ScenarioExpectation("F05_conflicting_labels", required_rule_ids=frozenset({"DR-DP-002"})),
    ScenarioExpectation("F06_target_leak_exact", required_rule_ids=frozenset({"DR-LK-001"})),
    ScenarioExpectation("F07_mixed_types", any_rule_ids=frozenset({"DR-TY-001", "DR-TY-002"})),
    ScenarioExpectation("F08_high_missing", required_rule_ids=frozenset({"DR-MS-002"})),
    ScenarioExpectation("F09_train_test_overlap", required_rule_ids=frozenset({"DR-SC-004"})),
    ScenarioExpectation("F10_group_overlap", required_rule_ids=frozenset({"DR-SC-006"})),
    ScenarioExpectation("F11_time_order_violation", required_rule_ids=frozenset({"DR-SC-007"})),
    ScenarioExpectation("F12_unseen_categories", required_rule_ids=frozenset({"DR-SC-008"})),
    ScenarioExpectation("F13_drift", required_rule_ids=frozenset({"DR-SC-010"})),
    ScenarioExpectation("F14_regression_clean", no_blocker_or_high=True),
    ScenarioExpectation("F15_regression_target_text", required_rule_ids=frozenset({"DR-TG-008"})),
    ScenarioExpectation("F16_sensitive_candidates", required_rule_ids=frozenset({"DR-TY-007"})),
)


def _verify_rule_scenarios(root: Path) -> list[dict[str, object]]:
    results: list[dict[str, object]] = []
    for expected in EXPECTATIONS:
        product = scan_project(root / expected.directory / "dataready.yaml")
        active = [
            finding for finding in product.report.findings if finding.status.value != "suppressed"
        ]
        rule_ids = {finding.rule_id for finding in active}
        missing = expected.required_rule_ids.difference(rule_ids)
        if missing:
            raise AssertionError(f"{expected.directory} missing findings: {sorted(missing)}")
        if expected.any_rule_ids and not expected.any_rule_ids.intersection(rule_ids):
            raise AssertionError(
                f"{expected.directory} expected one of {sorted(expected.any_rule_ids)}"
            )
        severe = [
            finding.rule_id
            for finding in active
            if finding.severity in {Severity.BLOCKER, Severity.HIGH}
        ]
        if expected.no_blocker_or_high and severe:
            raise AssertionError(f"{expected.directory} unexpected severe findings: {severe}")
        summary = product.report.run.summary
        assert summary is not None
        results.append(
            {
                "scenario": expected.directory,
                "readiness": summary.readiness.value,
                "finding_count": len(active),
                "verified_rule_ids": sorted(
                    expected.required_rule_ids.intersection(rule_ids)
                    or expected.any_rule_ids.intersection(rule_ids)
                ),
            }
        )
    return results


def _verify_report_security(root: Path, output_root: Path) -> list[dict[str, object]]:
    results: list[dict[str, object]] = []
    for scenario in ("F17_malicious_strings", "F18_html_injection"):
        product = scan_project(
            root / scenario / "dataready.yaml",
            output_dir=output_root,
            include_charts=False,
        )
        run_dir = render_scan_product(product)
        html = (run_dir / "report.html").read_text(encoding="utf-8")
        lowered = html.lower()
        if '<script>alert("column")</script>' in lowered:
            raise AssertionError("F18 user-controlled script tag was not escaped")
        if "<img src=x onerror=alert(1)>" in lowered:
            raise AssertionError("F18 user-controlled image tag was not escaped")
        if '<script src="http' in lowered or '<link href="http' in lowered:
            raise AssertionError(f"{scenario} report contains an external asset")
        workbook = load_workbook(run_dir / "findings.xlsx", read_only=True, data_only=False)
        try:
            for sheet in workbook.worksheets:
                for row in sheet.iter_rows():
                    for cell in row:
                        value = cell.value
                        if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
                            raise AssertionError(
                                f"{scenario} unsafe spreadsheet cell in {sheet.title}"
                            )
        finally:
            workbook.close()
        results.append({"scenario": scenario, "run_dir": str(run_dir), "secure": True})
    return results


def _verify_corrupt_xlsx(root: Path) -> dict[str, object]:
    try:
        scan_project(root / "F19_corrupt_xlsx" / "dataready.yaml")
    except DataReadyError as exc:
        if exc.code not in {ErrorCode.INPUT_XLSX_INVALID, ErrorCode.INPUT_XLSX_UNSAFE_ARCHIVE}:
            raise AssertionError(f"F19 returned unexpected error: {exc.code}") from exc
        return {"scenario": "F19_corrupt_xlsx", "error_code": exc.code.value}
    raise AssertionError("F19 corrupt XLSX was accepted")


def _verify_rescan(root: Path, output_root: Path) -> dict[str, object]:
    directory = root / "F20_rescan_resolved"
    baseline = scan_project(directory / "baseline.yaml", output_dir=output_root)
    baseline_dir = render_scan_product(baseline)
    candidate = rescan_project(
        baseline_dir,
        config_path=directory / "candidate.yaml",
        output_dir=output_root,
    )
    comparison = candidate.report.comparison
    assert comparison is not None
    resolved = {
        item.baseline.rule_id
        for item in comparison.findings
        if item.status is ComparisonStatus.RESOLVED and item.baseline is not None
    }
    if "DR-MS-002" not in resolved:
        raise AssertionError("F20 did not resolve DR-MS-002")
    render_scan_product(candidate)
    summary = candidate.report.run.summary
    assert summary is not None
    if summary.readiness not in {Readiness.PASS, Readiness.CONDITIONAL_PASS, Readiness.FAIL}:
        raise AssertionError("F20 candidate readiness missing")
    return {
        "scenario": "F20_rescan_resolved",
        "resolved_rule_ids": sorted(resolved),
        "candidate_readiness": summary.readiness.value,
    }


def verify(root: Path, output_root: Path) -> dict[str, object]:
    generate(root)
    results = _verify_rule_scenarios(root)
    results.extend(_verify_report_security(root, output_root))
    results.append(_verify_corrupt_xlsx(root))
    results.append(_verify_rescan(root, output_root))
    return {"ok": True, "verified": len(results), "results": results}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, help="Keep generated fixtures in this directory")
    parser.add_argument("--output", type=Path, help="Keep generated reports in this directory")
    arguments = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="dataready-acceptance-") as temporary:
        base = Path(temporary)
        fixture_root = (arguments.fixtures or base / "fixtures").resolve(strict=False)
        output_root = (arguments.output or base / "reports").resolve(strict=False)
        result = verify(fixture_root, output_root)
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
