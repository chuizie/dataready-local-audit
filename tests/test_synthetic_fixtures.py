"""Deterministic F01-F20 synthetic fixture generator tests."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.generate_synthetic_fixtures import generate
from scripts.verify_synthetic_fixtures import verify


def test_generator_creates_all_scenarios_reproducibly(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"

    generate(first)
    generate(second)

    first_manifest = json.loads((first / "manifest.json").read_text(encoding="utf-8"))
    second_manifest = json.loads((second / "manifest.json").read_text(encoding="utf-8"))
    scenarios = sorted(path.name for path in first.iterdir() if path.is_dir())
    assert scenarios == [
        "F01_clean_classification",
        "F02_target_missing",
        "F03_target_constant",
        "F04_exact_duplicate",
        "F05_conflicting_labels",
        "F06_target_leak_exact",
        "F07_mixed_types",
        "F08_high_missing",
        "F09_train_test_overlap",
        "F10_group_overlap",
        "F11_time_order_violation",
        "F12_unseen_categories",
        "F13_drift",
        "F14_regression_clean",
        "F15_regression_target_text",
        "F16_sensitive_candidates",
        "F17_malicious_strings",
        "F18_html_injection",
        "F19_corrupt_xlsx",
        "F20_rescan_resolved",
    ]
    assert first_manifest == second_manifest


def test_all_twenty_acceptance_scenarios(tmp_path: Path) -> None:
    result = verify(tmp_path / "fixtures", tmp_path / "reports")

    assert result["ok"] is True
    assert result["verified"] == 20
