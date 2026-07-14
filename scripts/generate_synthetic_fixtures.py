"""Generate the deterministic F01-F20 DataReady fixture catalog."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

SEED = 20260713


def _write_csv(path: Path, frame: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False, encoding="utf-8", lineterminator="\n")


def _config(
    name: str,
    *,
    task: str = "classification",
    mode: str = "single",
    target: str = "target",
    scan_mode: str = "standard",
    ids: list[str] | None = None,
    groups: list[str] | None = None,
    time_column: str | None = None,
    split: dict[str, Any] | None = None,
    primary: str = "data.csv",
    train: str = "train.csv",
    test: str = "test.csv",
) -> dict[str, Any]:
    datasets = (
        {
            "primary": {
                "role": "primary",
                "path": primary,
                "format": "csv",
                "encoding": "utf-8",
                "delimiter": ",",
            }
        }
        if mode == "single"
        else {
            "train": {
                "role": "train",
                "path": train,
                "format": "csv",
                "encoding": "utf-8",
                "delimiter": ",",
            },
            "test": {
                "role": "test",
                "path": test,
                "format": "csv",
                "encoding": "utf-8",
                "delimiter": ",",
            },
        }
    )
    return {
        "schema_version": "1.0",
        "project_name": name,
        "project_slug": name.replace("_", "-"),
        "task_type": task,
        "dataset_mode": mode,
        "scan_mode": scan_mode,
        "random_seed": 42,
        "evidence_mode": "masked",
        "output_dir": "./output",
        "datasets": datasets,
        "column_roles": {
            "target": target,
            "ids": ids or ["id"],
            "groups": groups or [],
            "time": time_column,
        },
        "split": split or {"strategy": "unknown"},
    }


def _write_config(directory: Path, payload: dict[str, Any], name: str = "dataready.yaml") -> None:
    (directory / name).write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def _classification(rng: np.random.Generator, rows: int = 1000) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "id": [f"SYN-{index:05d}" for index in range(rows)],
            "age": rng.integers(18, 75, rows),
            "income": np.round(rng.lognormal(10.4, 0.35, rows), 2),
            "score": np.round(rng.normal(600, 75, rows), 6),
            "city": rng.choice(["北京", "上海", "深圳", "成都"], rows),
            "target": np.arange(rows) % 2,
        }
    )


def generate(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)

    f01 = root / "F01_clean_classification"
    frame = _classification(rng)
    frame.loc[np.arange(0, len(frame), 25), "income"] = np.nan
    _write_csv(f01 / "data.csv", frame)
    _write_config(f01, _config("f01-clean-classification"))

    f02 = root / "F02_target_missing"
    frame = _classification(rng)
    frame.loc[:249, "target"] = np.nan
    _write_csv(f02 / "data.csv", frame)
    _write_config(f02, _config("f02-target-missing", scan_mode="quick"))

    f03 = root / "F03_target_constant"
    frame = _classification(rng)
    frame["target"] = 1
    _write_csv(f03 / "data.csv", frame)
    _write_config(f03, _config("f03-target-constant", scan_mode="quick"))

    f04 = root / "F04_exact_duplicate"
    base = _classification(rng, 900)
    frame = pd.concat([base, base.iloc[:100]], ignore_index=True)
    _write_csv(f04 / "data.csv", frame)
    _write_config(f04, _config("f04-exact-duplicate", scan_mode="quick"))

    f05 = root / "F05_conflicting_labels"
    frame = _classification(rng)
    conflicting = frame.iloc[:20].copy()
    conflicting["id"] = [f"CONFLICT-{index:03d}" for index in range(20)]
    conflicting["target"] = 1 - conflicting["target"]
    feature_columns = ["age", "income", "score", "city"]
    frame.loc[20:39, feature_columns] = conflicting[feature_columns].to_numpy()
    frame.loc[20:39, "target"] = conflicting["target"].to_numpy()
    _write_csv(f05 / "data.csv", frame)
    _write_config(f05, _config("f05-conflicting-labels", scan_mode="quick"))

    f06 = root / "F06_target_leak_exact"
    frame = _classification(rng)
    frame["feature_copy"] = frame["target"]
    _write_csv(f06 / "data.csv", frame)
    _write_config(f06, _config("f06-target-leak-exact"))

    f07 = root / "F07_mixed_types"
    frame = _classification(rng)
    frame["age"] = frame["age"].astype("string")
    frame.loc[0:14, "age"] = "unknown"
    frame.loc[15:29, "age"] = "2026-01-01"
    _write_csv(f07 / "data.csv", frame)
    _write_config(f07, _config("f07-mixed-types", scan_mode="quick"))

    f08 = root / "F08_high_missing"
    frame = _classification(rng)
    frame["feature_x"] = np.nan
    frame.loc[:29, "feature_x"] = rng.normal(size=30)
    _write_csv(f08 / "data.csv", frame)
    _write_config(f08, _config("f08-high-missing", scan_mode="quick"))

    f09 = root / "F09_train_test_overlap"
    train = _classification(rng)
    test = _classification(rng, 500).drop(columns=["target"])
    test.loc[:9, ["id", "age", "income", "score", "city"]] = train.loc[
        :9, ["id", "age", "income", "score", "city"]
    ].to_numpy()
    _write_csv(f09 / "train.csv", train)
    _write_csv(f09 / "test.csv", test)
    _write_config(
        f09,
        _config(
            "f09-train-test-overlap",
            mode="train_test",
            scan_mode="quick",
            split={"strategy": "random", "expected_entity_disjoint": True},
        ),
    )

    f10 = root / "F10_group_overlap"
    train = _classification(rng)
    train["user_group"] = [f"G-{index // 5:04d}" for index in range(len(train))]
    test = _classification(rng, 500).drop(columns=["target"])
    test["user_group"] = [f"G-{100 + index // 5:04d}" for index in range(len(test))]
    _write_csv(f10 / "train.csv", train)
    _write_csv(f10 / "test.csv", test)
    _write_config(
        f10,
        _config(
            "f10-group-overlap",
            mode="train_test",
            scan_mode="quick",
            groups=["user_group"],
            split={"strategy": "group", "expected_group_disjoint": True},
        ),
    )

    f11 = root / "F11_time_order_violation"
    train = _classification(rng)
    train["event_time"] = pd.date_range("2025-01-01", periods=len(train), freq="D")
    test = _classification(rng, 500).drop(columns=["target"])
    test["event_time"] = pd.date_range("2026-01-01", periods=len(test), freq="D")
    _write_csv(f11 / "train.csv", train)
    _write_csv(f11 / "test.csv", test)
    _write_config(
        f11,
        _config(
            "f11-time-order-violation",
            mode="train_test",
            scan_mode="quick",
            time_column="event_time",
            split={"strategy": "time", "train_before_test": True},
        ),
    )

    f12 = root / "F12_unseen_categories"
    train = _classification(rng)
    test = _classification(rng, 500).drop(columns=["target"])
    test.loc[:39, "city"] = "火星城"
    _write_csv(f12 / "train.csv", train)
    _write_csv(f12 / "test.csv", test)
    _write_config(
        f12,
        _config(
            "f12-unseen-categories",
            mode="train_test",
            split={"strategy": "random"},
        ),
    )

    f13 = root / "F13_drift"
    train = _classification(rng)
    test = _classification(rng, 500).drop(columns=["target"])
    test["income"] = test["income"] * 3 + 100_000
    _write_csv(f13 / "train.csv", train)
    _write_csv(f13 / "test.csv", test)
    _write_config(
        f13,
        _config("f13-drift", mode="train_test", split={"strategy": "random"}),
    )

    f14 = root / "F14_regression_clean"
    rows = 1000
    x1 = rng.normal(size=rows)
    x2 = rng.normal(size=rows)
    frame = pd.DataFrame(
        {
            "id": [f"REG-{index:05d}" for index in range(rows)],
            "feature_a": x1,
            "feature_b": x2,
            "target": 2 * x1 - x2 + rng.normal(0, 1.5, rows),
        }
    )
    _write_csv(f14 / "data.csv", frame)
    _write_config(f14, _config("f14-regression-clean", task="regression"))

    f15 = root / "F15_regression_target_text"
    frame = frame.copy()
    frame["target"] = frame["target"].astype("string")
    frame.loc[:299, "target"] = "not-a-number"
    _write_csv(f15 / "data.csv", frame)
    _write_config(f15, _config("f15-regression-target-text", task="regression"))

    f16 = root / "F16_sensitive_candidates"
    frame = _classification(rng)
    frame["phone"] = [f"139{index:08d}" for index in range(len(frame))]
    frame["email"] = [f"synthetic{index}@example.invalid" for index in range(len(frame))]
    frame["id_card"] = [f"110101199001{index:06d}"[:18] for index in range(len(frame))]
    _write_csv(f16 / "data.csv", frame)
    _write_config(f16, _config("f16-sensitive-candidates", scan_mode="quick"))

    f17 = root / "F17_malicious_strings"
    frame = _classification(rng)
    frame["comment"] = [
        '=HYPERLINK("https://example.invalid","x")',
        "+cmd|' /C calc'!A0",
        "-2+3",
        "@SUM(1,2)",
    ] * 250
    _write_csv(f17 / "data.csv", frame)
    _write_config(f17, _config("f17-malicious-strings", scan_mode="quick"))

    f18 = root / "F18_html_injection"
    frame = _classification(rng)
    frame['<script>alert("column")</script>'] = ["<img src=x onerror=alert(1)>"] * len(frame)
    _write_csv(f18 / "data.csv", frame)
    _write_config(f18, _config("f18-html-injection", scan_mode="quick"))

    f19 = root / "F19_corrupt_xlsx"
    f19.mkdir(parents=True, exist_ok=True)
    (f19 / "corrupt.xlsx").write_bytes(b"PK\x03\x04controlled-corrupt-synthetic")
    config = _config("f19-corrupt-xlsx", primary="corrupt.xlsx", scan_mode="quick")
    config["datasets"]["primary"] = {
        "role": "primary",
        "path": "corrupt.xlsx",
        "format": "xlsx",
        "sheet_name": "Data",
    }
    _write_config(f19, config)

    f20 = root / "F20_rescan_resolved"
    baseline = _classification(rng)
    baseline["feature_x"] = np.nan
    baseline.loc[:29, "feature_x"] = rng.normal(size=30)
    candidate = baseline.copy()
    candidate["feature_x"] = rng.normal(size=len(candidate))
    _write_csv(f20 / "baseline.csv", baseline)
    _write_csv(f20 / "candidate.csv", candidate)
    _write_config(
        f20,
        _config(
            "f20-rescan-resolved",
            primary="baseline.csv",
            scan_mode="quick",
        ),
        "baseline.yaml",
    )
    _write_config(
        f20,
        _config(
            "f20-rescan-resolved",
            primary="candidate.csv",
            scan_mode="quick",
        ),
        "candidate.yaml",
    )

    files = sorted(item for item in root.rglob("*") if item.is_file())
    manifest = {
        "seed": SEED,
        "files": {
            str(path.relative_to(root)).replace("\\", "/"): hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
            for path in files
        },
    }
    (root / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2),
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("synthetic_fixtures"),
        help="Target directory (default: ./synthetic_fixtures)",
    )
    arguments = parser.parse_args()
    generate(arguments.output.expanduser().resolve(strict=False))
    print(f"Generated F01-F20 under {arguments.output}")


if __name__ == "__main__":
    main()
