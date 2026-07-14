"""Safe declarative custom-constraint evaluators."""

from __future__ import annotations

import re

import pandas as pd

from dataready.models import CustomRuleSpec, CustomRuleType, DatasetRole, Finding
from dataready.rules.base import RuleContext, RuleDefinition
from dataready.rules.helpers import make_finding, ratio, row_references

TYPE_TO_RULE_ID = {
    CustomRuleType.REQUIRED_COLUMN: "DR-CU-001",
    CustomRuleType.NOT_NULL: "DR-CU-002",
    CustomRuleType.UNIQUE: "DR-CU-003",
    CustomRuleType.NUMERIC_RANGE: "DR-CU-004",
    CustomRuleType.ALLOWED_VALUES: "DR-CU-005",
    CustomRuleType.REGEX: "DR-CU-006",
    CustomRuleType.DATETIME_RANGE: "DR-CU-007",
}


def _selected_roles(context: RuleContext, spec: CustomRuleSpec) -> list[DatasetRole]:
    selected = spec.dataset_roles or list(context.datasets)
    return sorted(
        (role for role in selected if role in context.datasets), key=lambda role: role.value
    )


def _violation_finding(
    context: RuleContext,
    definition: RuleDefinition,
    spec: CustomRuleSpec,
    role: DatasetRole,
    frame: pd.DataFrame,
    mask: pd.Series,
    *,
    columns: list[str],
    metric_name: str,
    detail: str,
) -> Finding | None:
    mask = mask.fillna(False).astype(bool)
    count = int(mask.sum())
    if not count:
        return None
    return make_finding(
        context,
        definition,
        dataset_roles=[role],
        columns=columns,
        severity=spec.severity,
        summary=f"自定义约束 {spec.id}：{detail}，影响 {count} 行。",
        impact=spec.description,
        recommendation="按已确认的业务约束修复源数据副本，并保留变更记录。",
        metric_name=metric_name,
        metric_value=count,
        affected_rows=count,
        affected_ratio=ratio(count, len(frame)),
        evidence=row_references(
            context,
            role,
            frame,
            frame.index[mask],
            column=columns[0] if len(columns) == 1 else None,
        ),
        discriminator=spec.id,
        tags=["custom", spec.id],
    )


def evaluate_custom_type(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings: list[Finding] = []
    specs = [
        item
        for item in context.config.rules.custom_rules
        if TYPE_TO_RULE_ID[item.type] == definition.rule_id
    ]
    for spec in specs:
        for role in _selected_roles(context, spec):
            frame = context.datasets[role].frame
            if spec.type is CustomRuleType.REQUIRED_COLUMN:
                assert spec.column is not None
                if spec.column not in frame.columns:
                    findings.append(
                        make_finding(
                            context,
                            definition,
                            dataset_roles=[role],
                            columns=[spec.column],
                            severity=spec.severity,
                            summary=f"自定义约束 {spec.id}：缺少必需列 {spec.column!r}。",
                            impact=spec.description,
                            recommendation="恢复该列，或在确认契约变更后更新配置。",
                            metric_name="missing_required_column",
                            metric_value=True,
                            discriminator=spec.id,
                            tags=["custom", spec.id],
                        )
                    )
                continue

            columns = spec.columns or ([spec.column] if spec.column else [])
            if not columns or any(column not in frame.columns for column in columns):
                continue
            if spec.type is CustomRuleType.NOT_NULL:
                series = frame[columns[0]]
                mask = series.isna()
                if pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series):
                    mask = mask | series.astype("string").str.fullmatch(r"\s*", na=False)
                item = _violation_finding(
                    context,
                    definition,
                    spec,
                    role,
                    frame,
                    mask,
                    columns=columns,
                    metric_name="not_null_violation_count",
                    detail=f"列 {columns[0]!r} 存在空值",
                )
            elif spec.type is CustomRuleType.UNIQUE:
                mask = frame.duplicated(subset=columns, keep=False)
                item = _violation_finding(
                    context,
                    definition,
                    spec,
                    role,
                    frame,
                    mask,
                    columns=columns,
                    metric_name="unique_violation_count",
                    detail="配置键不唯一",
                )
            elif spec.type is CustomRuleType.NUMERIC_RANGE:
                series = frame[columns[0]]
                numeric = pd.to_numeric(series, errors="coerce")
                mask = series.notna() & numeric.isna()
                if not spec.allow_missing:
                    mask = mask | series.isna()
                if spec.min is not None:
                    mask = mask | (
                        numeric.lt(spec.min) if spec.min_inclusive else numeric.le(spec.min)
                    )
                if spec.max is not None:
                    mask = mask | (
                        numeric.gt(spec.max) if spec.max_inclusive else numeric.ge(spec.max)
                    )
                item = _violation_finding(
                    context,
                    definition,
                    spec,
                    role,
                    frame,
                    mask,
                    columns=columns,
                    metric_name="numeric_range_violation_count",
                    detail=f"列 {columns[0]!r} 超出显式数值范围",
                )
            elif spec.type is CustomRuleType.ALLOWED_VALUES:
                series = frame[columns[0]]
                mask = series.notna() & ~series.isin(spec.values)
                if not spec.allow_missing:
                    mask = mask | series.isna()
                item = _violation_finding(
                    context,
                    definition,
                    spec,
                    role,
                    frame,
                    mask,
                    columns=columns,
                    metric_name="allowed_values_violation_count",
                    detail=f"列 {columns[0]!r} 出现允许集合外的值",
                )
            elif spec.type is CustomRuleType.REGEX:
                assert spec.pattern is not None
                series = frame[columns[0]]
                re.compile(spec.pattern)
                non_null = series.notna()
                matched = series.astype("string").str.fullmatch(spec.pattern, na=False)
                mask = non_null & ~matched
                if not spec.allow_missing:
                    mask = mask | ~non_null
                item = _violation_finding(
                    context,
                    definition,
                    spec,
                    role,
                    frame,
                    mask,
                    columns=columns,
                    metric_name="regex_violation_count",
                    detail=f"列 {columns[0]!r} 不匹配安全正则",
                )
            else:
                series = frame[columns[0]]
                parsed = pd.to_datetime(series, errors="coerce", utc=True)
                mask = series.notna() & parsed.isna()
                if not spec.allow_missing:
                    mask = mask | series.isna()
                if spec.start is not None:
                    start = pd.Timestamp(spec.start)
                    start = (
                        start.tz_localize("UTC")
                        if start.tzinfo is None
                        else start.tz_convert("UTC")
                    )
                    mask = mask | parsed.lt(start)
                if spec.end is not None:
                    end = pd.Timestamp(spec.end)
                    end = end.tz_localize("UTC") if end.tzinfo is None else end.tz_convert("UTC")
                    mask = mask | parsed.gt(end)
                item = _violation_finding(
                    context,
                    definition,
                    spec,
                    role,
                    frame,
                    mask,
                    columns=columns,
                    metric_name="datetime_range_violation_count",
                    detail=f"列 {columns[0]!r} 超出显式日期范围",
                )
            if item is not None:
                findings.append(item)
    return findings


CUSTOM_EVALUATORS = {rule_id: evaluate_custom_type for rule_id in TYPE_TO_RULE_ID.values()}
