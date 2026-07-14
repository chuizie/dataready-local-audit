"""Macro-free, formula-safe findings workbook writer."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from dataready.application.models import AnalysisReport
from dataready.models import ProjectConfig, Severity
from dataready.reporting.sanitizers import spreadsheet_cell

HEADER_FILL = PatternFill("solid", fgColor="24343B")
HEADER_FONT = Font(color="FFFFFF", bold=True)


def _sheet(
    workbook: Workbook,
    name: str,
    headers: Sequence[str],
    rows: Iterable[Sequence[Any]],
) -> Worksheet:
    worksheet = workbook.create_sheet(name)
    worksheet.append([spreadsheet_cell(value) for value in headers])
    for row in rows:
        worksheet.append([spreadsheet_cell(value) for value in row])
    for cell in worksheet[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center")
    worksheet.freeze_panes = "A2"
    worksheet.auto_filter.ref = worksheet.dimensions
    for column_index, header in enumerate(headers, start=1):
        values = [str(header)]
        values.extend(
            str(worksheet.cell(row=row, column=column_index).value or "")
            for row in range(2, min(worksheet.max_row, 200) + 1)
        )
        width = min(max(len(value) for value in values) + 2, 48)
        worksheet.column_dimensions[get_column_letter(column_index)].width = max(width, 10)
    for row in worksheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    return worksheet


def write_findings_workbook(
    path: Path,
    report: AnalysisReport,
    config: ProjectConfig,
) -> None:
    workbook = Workbook()
    workbook.remove(workbook.active)
    summary = report.run.summary
    assert summary is not None
    _sheet(
        workbook,
        "Summary",
        ("字段", "值"),
        (
            ("项目", report.run.project_name),
            ("run_id", report.run.run_id),
            ("readiness", summary.readiness.value),
            ("总发现", summary.total_findings),
            ("BLOCKER", summary.counts_by_severity.get(Severity.BLOCKER, 0)),
            ("HIGH", summary.counts_by_severity.get(Severity.HIGH, 0)),
            ("已执行规则", summary.executed_rules),
            ("跳过规则", summary.skipped_rules),
            ("失败规则", summary.failed_rules),
            ("config_hash", report.run.config_hash),
        ),
    )
    _sheet(
        workbook,
        "Findings",
        (
            "严重程度",
            "规则",
            "标题",
            "数据集",
            "列",
            "摘要",
            "指标",
            "指标值",
            "阈值",
            "影响行数",
            "影响比例",
            "置信度",
            "建议",
            "局限",
            "状态",
            "抑制原因",
            "fingerprint",
        ),
        (
            (
                item.severity.value,
                item.rule_id,
                item.title_rendered,
                ", ".join(role.value for role in item.dataset_roles),
                ", ".join(item.columns),
                item.summary,
                item.metric_name,
                item.metric_value,
                item.threshold,
                item.affected_rows,
                item.affected_ratio,
                item.confidence.value,
                item.recommendation,
                item.limitation,
                item.status.value,
                item.suppression_reason,
                item.fingerprint,
            )
            for item in report.findings
        ),
    )
    _sheet(
        workbook,
        "Actions",
        ("优先级", "严重程度", "标题", "行动", "关联 fingerprints"),
        (
            (
                item.priority,
                item.severity.value,
                item.title,
                item.action,
                ", ".join(item.finding_fingerprints),
            )
            for item in summary.top_actions
        ),
    )
    _sheet(
        workbook,
        "Rule_Execution",
        (
            "rule_id",
            "version",
            "status",
            "duration_ms",
            "findings",
            "sampled",
            "skipped_reason",
            "safe_error_code",
            "severity_override",
            "threshold_override",
        ),
        (
            (
                item.rule_id,
                item.rule_version,
                item.status.value,
                item.duration_ms,
                item.findings_count,
                item.sampled,
                item.skipped_reason,
                item.safe_error_code,
                item.severity_override.value if item.severity_override else None,
                item.threshold_override_applied,
            )
            for item in report.run.rule_manifest
        ),
    )
    profile_rows = []
    for role, profile in report.profiles.profiles.items():
        for column in profile.column_profiles.values():
            profile_rows.append(
                (
                    role.value,
                    column.name,
                    column.raw_dtype,
                    column.inferred_type.value,
                    column.type_confidence.value,
                    column.non_null_count,
                    column.missing_count,
                    column.missing_ratio,
                    column.unique_count,
                    column.unique_ratio,
                    column.infinite_count,
                    column.empty_string_count,
                    column.sensitive_kind,
                    "; ".join(column.reasons),
                )
            )
    _sheet(
        workbook,
        "Dataset_Profiles",
        (
            "dataset_role",
            "column",
            "raw_dtype",
            "semantic_type",
            "type_confidence",
            "non_null",
            "missing",
            "missing_ratio",
            "unique",
            "unique_ratio",
            "infinite",
            "empty_string",
            "sensitive_kind",
            "reasons",
        ),
        profile_rows,
    )
    _sheet(
        workbook,
        "Suppressions",
        ("rule_id", "dataset_role", "columns", "reason", "expires_at", "created_by"),
        (
            (
                item.rule_id,
                item.dataset_role.value if item.dataset_role else None,
                ", ".join(item.columns),
                item.reason,
                item.expires_at_utc.isoformat() if item.expires_at_utc else None,
                item.created_by,
            )
            for item in config.rules.suppressions
        ),
    )
    if report.comparison is not None:
        _sheet(
            workbook,
            "Comparison",
            ("fingerprint", "status", "baseline_rule", "candidate_rule"),
            (
                (
                    item.fingerprint,
                    item.status.value,
                    item.baseline.rule_id if item.baseline else None,
                    item.candidate.rule_id if item.candidate else None,
                )
                for item in report.comparison.findings
            ),
        )
    workbook.properties.creator = "DataReady"
    workbook.properties.title = f"{report.run.project_name} findings"
    workbook.save(path)
    workbook.close()
