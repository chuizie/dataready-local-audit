"""Baseline validation, candidate scanning and stable finding comparison."""

from __future__ import annotations

import tempfile
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from dataready.application.models import AnalysisReport, ScanProduct
from dataready.application.scan_service import scan_project
from dataready.config import load_project_config
from dataready.errors import DataReadyError, ErrorCode
from dataready.models import (
    ComparisonReport,
    ComparisonStatus,
    DatasetMode,
    Finding,
    FindingComparison,
    FindingStatus,
)


def _baseline_file(path: str | Path) -> tuple[Path, Path]:
    candidate = Path(path).expanduser()
    report_path = candidate / "report.json" if candidate.is_dir() else candidate
    try:
        resolved = report_path.resolve(strict=True)
    except (OSError, FileNotFoundError) as exc:
        raise DataReadyError(
            ErrorCode.BASELINE_INVALID,
            "找不到 baseline report.json。",
            "请将 --baseline-run 指向旧运行目录或 report.json。",
        ) from exc
    if not resolved.is_file() or resolved.name.lower() != "report.json":
        raise DataReadyError(
            ErrorCode.BASELINE_INVALID,
            "baseline 必须是 DataReady report.json。",
            "请将 --baseline-run 指向旧运行目录或 report.json。",
        )
    return resolved, resolved.parent


def load_baseline(path: str | Path) -> tuple[AnalysisReport, Path]:
    report_path, run_dir = _baseline_file(path)
    try:
        if report_path.stat().st_size > 100 * 1024 * 1024:
            raise DataReadyError(
                ErrorCode.BASELINE_INVALID,
                "baseline report.json 超过安全大小限制。",
                "请确认文件来自受信任的 DataReady 运行。",
            )
        report = AnalysisReport.model_validate_json(report_path.read_text(encoding="utf-8"))
    except DataReadyError:
        raise
    except (OSError, UnicodeError, ValidationError, ValueError) as exc:
        raise DataReadyError(
            ErrorCode.BASELINE_INVALID,
            "baseline report.json 无效或版本不兼容。",
            "请使用完整、未修改的 DataReady 运行目录。",
            cause_type=type(exc).__name__,
        ) from exc
    if report.run.summary is None:
        raise DataReadyError(
            ErrorCode.BASELINE_INVALID,
            "baseline 缺少 readiness 摘要。",
            "请使用成功完成的 DataReady 运行。",
        )
    return report, run_dir


def _finding_signature(finding: Finding) -> tuple[Any, ...]:
    return (
        finding.rule_id,
        finding.rule_version,
        finding.severity,
        finding.status,
        tuple(finding.dataset_roles),
        tuple(finding.columns),
        finding.metric_name,
        finding.metric_value,
        finding.threshold
        if isinstance(finding.threshold, (str, int, float, bool, type(None)))
        else str(finding.threshold),
        finding.affected_rows,
        finding.affected_ratio,
    )


def compare_reports(
    baseline: AnalysisReport,
    candidate: AnalysisReport,
) -> ComparisonReport:
    baseline_by_id = {item.fingerprint: item for item in baseline.findings}
    candidate_by_id = {item.fingerprint: item for item in candidate.findings}
    comparisons: list[FindingComparison] = []
    for fingerprint in sorted(set(baseline_by_id).union(candidate_by_id)):
        left = baseline_by_id.get(fingerprint)
        right = candidate_by_id.get(fingerprint)
        if right is not None and right.status is FindingStatus.SUPPRESSED:
            status = ComparisonStatus.SUPPRESSED
        elif left is None:
            status = ComparisonStatus.NEW
        elif right is None:
            status = ComparisonStatus.RESOLVED
        elif _finding_signature(left) == _finding_signature(right):
            status = ComparisonStatus.UNCHANGED
        else:
            status = ComparisonStatus.CHANGED
        comparisons.append(
            FindingComparison(
                fingerprint=fingerprint,
                status=status,
                baseline=left,
                candidate=right,
            )
        )
    counts = Counter(item.status for item in comparisons)
    config_changed = baseline.run.config_hash != candidate.run.config_hash
    catalog_changed = baseline.rule_catalog_version != candidate.rule_catalog_version
    warnings: list[str] = []
    if config_changed:
        warnings.append("配置哈希发生变化，部分 finding 变化可能来自配置而非数据。")
    if catalog_changed:
        warnings.append("规则目录版本发生变化，结果可能不可直接比较。")
    baseline_summary = baseline.run.summary
    candidate_summary = candidate.run.summary
    assert baseline_summary is not None
    assert candidate_summary is not None
    return ComparisonReport(
        baseline_run_id=baseline.run.run_id,
        candidate_run_id=candidate.run.run_id,
        baseline_readiness=baseline_summary.readiness,
        candidate_readiness=candidate_summary.readiness,
        counts_by_status={status: counts.get(status, 0) for status in ComparisonStatus},
        findings=comparisons,
        config_changed=config_changed,
        rule_catalog_changed=catalog_changed,
        warnings=warnings,
    )


def _config_payload(
    baseline_dir: Path,
    *,
    config_path: Path | None,
) -> dict[str, Any]:
    if config_path is not None:
        loaded = load_project_config(config_path)
        payload = loaded.config.model_dump(mode="json", by_alias=True)
        for key in ("primary", "train", "test"):
            spec = payload["datasets"].get(key)
            if spec is None:
                continue
            source = Path(spec["path"])
            if not source.is_absolute():
                source = loaded.base_dir / source
            spec["path"] = str(source.resolve(strict=True))
        return payload
    snapshot = baseline_dir / "config.snapshot.yaml"
    try:
        payload = yaml.safe_load(snapshot.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise DataReadyError(
            ErrorCode.BASELINE_INVALID,
            "baseline 缺少有效的 config.snapshot.yaml。",
            "请提供 --config，或使用完整旧运行目录。",
            cause_type=type(exc).__name__,
        ) from exc
    if not isinstance(payload, dict):
        raise DataReadyError(
            ErrorCode.BASELINE_INVALID,
            "baseline 配置快照结构无效。",
            "请提供 --config。",
        )
    return payload


def rescan_project(
    baseline_run: str | Path,
    *,
    config_path: Path | None = None,
    file_path: Path | None = None,
    train_path: Path | None = None,
    test_path: Path | None = None,
    output_dir: Path | None = None,
) -> ScanProduct:
    baseline, baseline_dir = load_baseline(baseline_run)
    payload = _config_payload(baseline_dir, config_path=config_path)
    mode = DatasetMode(payload["dataset_mode"])
    datasets = payload["datasets"]
    if mode is DatasetMode.SINGLE:
        if train_path is not None or test_path is not None:
            raise DataReadyError(
                ErrorCode.CONFIG_SCHEMA_INVALID,
                "single 模式不能使用 --train 或 --test。",
                "请使用 --file 提供复检输入。",
            )
        if file_path is not None:
            datasets["primary"]["path"] = str(file_path.resolve(strict=True))
    else:
        if file_path is not None:
            raise DataReadyError(
                ErrorCode.CONFIG_SCHEMA_INVALID,
                "train_test 模式不能使用 --file。",
                "请使用 --train 和 --test 覆盖复检输入。",
            )
        if train_path is not None:
            datasets["train"]["path"] = str(train_path.resolve(strict=True))
        if test_path is not None:
            datasets["test"]["path"] = str(test_path.resolve(strict=True))
    payload["output_dir"] = str(
        output_dir.resolve(strict=False) if output_dir is not None else baseline_dir.parent.parent
    )
    try:
        with tempfile.TemporaryDirectory(prefix="dataready-rescan-") as temporary:
            temporary_path = Path(temporary) / "dataready.yaml"
            temporary_path.write_text(
                yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )
            product = scan_project(temporary_path)
    except DataReadyError:
        raise
    except (OSError, ValueError) as exc:
        raise DataReadyError(
            ErrorCode.COMPARISON_FAILED,
            "准备复检配置失败。",
            "请显式提供 --config 和新的输入文件。",
            cause_type=type(exc).__name__,
        ) from exc
    comparison = compare_reports(baseline, product.report)
    report = product.report.model_copy(update={"comparison": comparison})
    return replace(product, report=report)
