"""Core P0 evaluators for structure, target, quality and type checks."""

from __future__ import annotations

import math
import unicodedata
from collections import Counter
from typing import Any

import numpy as np
import pandas as pd

from dataready.models import (
    DatasetRole,
    EvidenceItem,
    EvidenceType,
    Finding,
    RuleExecutionStatus,
    SemanticType,
    Severity,
)
from dataready.rules.base import RuleContext, RuleDefinition, RuleSkip
from dataready.rules.helpers import make_finding, ratio, row_references


def _roles(context: RuleContext) -> list[DatasetRole]:
    return sorted(context.datasets, key=lambda role: role.value)


def _training_role(context: RuleContext) -> DatasetRole:
    return DatasetRole.PRIMARY if DatasetRole.PRIMARY in context.datasets else DatasetRole.TRAIN


def _feature_columns(context: RuleContext, frame: pd.DataFrame) -> list[str]:
    excluded = {
        context.config.column_roles.target,
        *context.config.column_roles.ignored,
        *context.config.column_roles.ids,
    }
    return [str(column) for column in frame.columns if str(column) not in excluded]


def _target_data(context: RuleContext) -> tuple[DatasetRole, pd.DataFrame, pd.Series]:
    role = _training_role(context)
    frame = context.datasets[role].frame
    target = context.config.column_roles.target
    if target not in frame.columns:
        raise RuleSkip(RuleExecutionStatus.SKIPPED_DEPENDENCY, "训练数据缺少目标列")
    return role, frame, frame[target]


def _aggregate(
    role: DatasetRole,
    description: str,
    *,
    column: str | None = None,
    metadata: dict[str, str | int | float | bool | None] | None = None,
) -> EvidenceItem:
    return EvidenceItem(
        evidence_type=EvidenceType.AGGREGATE,
        dataset_role=role,
        column=column,
        description=description,
        metadata=metadata or {},
    )


def survived_preflight(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    """Preflight blockers are represented by structured errors before rule execution."""

    return []


def dataset_has_no_rows(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    for role in _roles(context):
        rows = len(context.datasets[role].frame)
        if rows == 0:
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[role],
                    summary=f"{role.value} 只有表头，没有数据行。",
                    impact="没有可用于训练或评估的观测。",
                    recommendation="补充有效数据行后重新扫描。",
                    metric_name="rows",
                    metric_value=0,
                )
            )
    return findings


def duplicate_column_names(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    for item in context.inspection.results:
        duplicate_count = len(item.column_names) - len(set(item.column_names))
        if duplicate_count:
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[item.dataset_role],
                    summary=f"{item.dataset_role.value} 表头存在 {duplicate_count} 个重复列名。",
                    impact="列引用可能指向错误字段，导致不可复现的建模输入。",
                    recommendation="在源数据副本中显式重命名重复列后重试。",
                    metric_name="duplicate_column_count",
                    metric_value=duplicate_count,
                )
            )
    return findings


def blank_column_names(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    for item in context.inspection.results:
        positions = [index + 1 for index, name in enumerate(item.column_names) if not name.strip()]
        if positions:
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[item.dataset_role],
                    summary=f"{item.dataset_role.value} 有 {len(positions)} 个空白列名。",
                    impact="空白列名无法稳定配置、追踪或审计。",
                    recommendation="为这些列显式命名后重新扫描。",
                    metric_name="blank_column_count",
                    metric_value=len(positions),
                    evidence=[
                        _aggregate(
                            item.dataset_role,
                            "空白列位置",
                            metadata={"positions": ",".join(map(str, positions[:20]))},
                        )
                    ],
                )
            )
    return findings


def normalized_column_collision(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    for item in context.inspection.results:
        normalized = [unicodedata.normalize("NFKC", name).strip() for name in item.column_names]
        counts = Counter(normalized)
        collision_count = sum(count - 1 for count in counts.values() if count > 1)
        if collision_count:
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[item.dataset_role],
                    summary=f"{item.dataset_role.value} 有 {collision_count} 个规范化列名冲突。",
                    impact="空白或 Unicode 差异可能让配置引用错误列。",
                    recommendation="确认列语义并在源数据副本中显式重命名。",
                    metric_name="normalized_collision_count",
                    metric_value=collision_count,
                )
            )
    return findings


def very_small_dataset(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    threshold = context.config.thresholds.min_rows_warning
    for role in _roles(context):
        rows = len(context.datasets[role].frame)
        if 0 < rows < threshold:
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[role],
                    summary=f"{role.value} 仅有 {rows} 行，低于提示阈值 {threshold}。",
                    impact="模型评估方差可能很大，复杂模型更容易过拟合。",
                    recommendation="评估不确定性，考虑交叉验证并控制模型复杂度。",
                    metric_name="rows",
                    metric_value=rows,
                    threshold=threshold,
                )
            )
    return findings


def high_dimension_low_sample(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    thresholds = context.config.thresholds
    for role in _roles(context):
        frame = context.datasets[role].frame
        rows = len(frame)
        features = _feature_columns(context, frame)
        dimension_ratio = ratio(len(features), rows)
        severity = None
        threshold = None
        if rows and dimension_ratio >= thresholds.high_dimension_high_ratio:
            severity, threshold = Severity.HIGH, thresholds.high_dimension_high_ratio
        elif rows and dimension_ratio >= thresholds.high_dimension_medium_ratio:
            severity, threshold = Severity.MEDIUM, thresholds.high_dimension_medium_ratio
        if severity is not None:
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[role],
                    severity=severity,
                    columns=features,
                    summary=f"{role.value} 的有效特征数/行数为 {dimension_ratio:.3f}。",
                    impact="维度相对样本量偏高，泛化误差与过拟合风险增加。",
                    recommendation="优先验证特征必要性，并使用正则化和稳健验证。",
                    limitation="该阈值是任务无关的启发式提示。",
                    metric_name="feature_row_ratio",
                    metric_value=dimension_ratio,
                    threshold=threshold,
                )
            )
    return findings


def xlsx_unevaluated_formula(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    for item in context.inspection.results:
        if item.formula_cells:
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[item.dataset_role],
                    summary=f"工作表包含 {item.formula_cells} 个公式单元格，缓存值未被信任。",
                    impact="公式缓存可能过期或为空，使加载值与工作簿显示不一致。",
                    recommendation="在 Excel 中重新计算并另存，或导出值为 CSV。",
                    limitation="DataReady 不执行宏，也不计算任意工作簿公式。",
                    metric_name="formula_cells",
                    metric_value=item.formula_cells,
                )
            )
    return findings


def target_not_configured(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    if context.config.column_roles.target.strip():
        return []
    role = _training_role(context)
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[role],
            summary="正式扫描未配置目标列。",
            impact="无法判断监督学习任务的数据就绪状态。",
            recommendation="在 column_roles.target 中明确目标列。",
        )
    ]


def target_column_missing(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    role = _training_role(context)
    frame = context.datasets[role].frame
    target = context.config.column_roles.target
    if target in frame.columns:
        return []
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[role],
            columns=[target],
            summary=f"配置的目标列 {target!r} 不在训练数据中。",
            impact="监督学习任务无法构造标签。",
            recommendation="核对目标列、工作表和数据版本。",
        )
    ]


def target_all_missing(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    role, _frame, target = _target_data(context)
    if target.notna().any():
        return []
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[role],
            columns=[str(target.name)],
            summary="目标列全部为空。",
            impact="没有可用标签，无法训练监督模型。",
            recommendation="恢复或重新标注目标值后再扫描。",
            metric_name="target_non_null",
            metric_value=0,
            affected_rows=len(target),
            affected_ratio=1.0 if len(target) else 0.0,
        )
    ]


def target_partially_missing(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    role, frame, target = _target_data(context)
    missing = target.isna()
    count = int(missing.sum())
    if count == 0 or count == len(target):
        return []
    missing_ratio = ratio(count, len(target))
    threshold = context.config.thresholds.target_missing_blocker_ratio
    severity = Severity.BLOCKER if missing_ratio >= threshold else Severity.HIGH
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[role],
            columns=[str(target.name)],
            severity=severity,
            summary=f"目标列有 {count} 行缺失，占 {missing_ratio:.2%}。",
            impact="缺失标签行不能按普通监督样本使用，直接填补会污染评估。",
            recommendation="确认这些行应排除、补标，还是用于独立的无监督任务。",
            metric_name="target_missing_ratio",
            metric_value=missing_ratio,
            threshold=threshold,
            affected_rows=count,
            affected_ratio=missing_ratio,
            evidence=row_references(
                context,
                role,
                frame,
                frame.index[missing],
                column=str(target.name),
            ),
        )
    ]


def target_constant(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    role, _frame, target = _target_data(context)
    unique = int(target.nunique(dropna=True))
    if unique > 1:
        return []
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[role],
            columns=[str(target.name)],
            summary=f"目标列非空唯一值数量为 {unique}。",
            impact="目标没有可学习的变化。",
            recommendation="核对标签生成逻辑、筛选条件和数据版本。",
            metric_name="target_unique_count",
            metric_value=unique,
            threshold=1,
        )
    ]


def classification_target_cardinality(
    context: RuleContext, definition: RuleDefinition
) -> list[Finding]:
    role, _frame, target = _target_data(context)
    non_null = target.dropna()
    classes = int(non_null.nunique())
    class_ratio = ratio(classes, len(non_null))
    thresholds = context.config.thresholds
    if not (
        classes > thresholds.classification_max_classes
        or class_ratio > thresholds.classification_max_class_ratio
    ):
        return []
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[role],
            columns=[str(target.name)],
            summary=f"分类目标有 {classes} 类，占非空样本 {class_ratio:.2%}。",
            impact="目标可能实际是连续值、标识符、排序或多标签字段。",
            recommendation="确认任务定义；DataReady 不会自动更改任务类型。",
            metric_name="target_class_count",
            metric_value=classes,
            threshold={
                "max_classes": thresholds.classification_max_classes,
                "max_class_ratio": thresholds.classification_max_class_ratio,
            },
        )
    ]


def class_imbalance(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    role, _frame, target = _target_data(context)
    counts = target.dropna().value_counts()
    if len(counts) < 2:
        return []
    minimum = int(counts.min())
    maximum = int(counts.max())
    minority_ratio = ratio(minimum, int(counts.sum()))
    count_ratio = ratio(maximum, minimum)
    thresholds = context.config.thresholds
    severity = None
    if (
        minority_ratio < thresholds.class_imbalance_high_minority_ratio
        or count_ratio > thresholds.class_imbalance_high_count_ratio
    ):
        severity = Severity.HIGH
    elif (
        minority_ratio < thresholds.class_imbalance_medium_minority_ratio
        or count_ratio > thresholds.class_imbalance_medium_count_ratio
    ):
        severity = Severity.MEDIUM
    if severity is None:
        return []
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[role],
            columns=[str(target.name)],
            severity=severity,
            summary=(f"最小类占比 {minority_ratio:.2%}，最大/最小类计数比 {count_ratio:.1f}。"),
            impact="随机划分和总体准确率可能掩盖少数类表现。",
            recommendation="使用分层划分和不平衡指标；采样仅在训练折内拟合。",
            metric_name="minority_class_ratio",
            metric_value=minority_ratio,
            threshold={
                "high_minority_ratio": thresholds.class_imbalance_high_minority_ratio,
                "medium_minority_ratio": thresholds.class_imbalance_medium_minority_ratio,
            },
            evidence=[
                _aggregate(
                    role,
                    "目标类别计数摘要",
                    column=str(target.name),
                    metadata={
                        "classes": len(counts),
                        "minimum_count": minimum,
                        "maximum_count": maximum,
                    },
                )
            ],
        )
    ]


def regression_target_non_numeric(
    context: RuleContext, definition: RuleDefinition
) -> list[Finding]:
    role, _frame, target = _target_data(context)
    non_null = target.dropna()
    parsed = pd.to_numeric(non_null, errors="coerce")
    parse_ratio = ratio(int(parsed.notna().sum()), len(non_null))
    threshold = context.config.thresholds.target_numeric_parse_ratio
    if not non_null.empty and parse_ratio >= threshold:
        return []
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[role],
            columns=[str(target.name)],
            summary=f"回归目标的安全数值解析率为 {parse_ratio:.2%}。",
            impact="非数值目标无法作为回归标签使用。",
            recommendation="统一数值格式、缺失符号和小数点后显式转换。",
            metric_name="numeric_parse_ratio",
            metric_value=parse_ratio,
            threshold=threshold,
        )
    ]


def regression_target_non_finite(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    role, frame, target = _target_data(context)
    numeric = pd.to_numeric(target, errors="coerce")
    values = numeric.to_numpy(dtype=float, na_value=np.nan)
    mask = pd.Series(np.isinf(values), index=target.index)
    count = int(mask.sum())
    if not count:
        return []
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[role],
            columns=[str(target.name)],
            summary=f"回归目标包含 {count} 个正/负无穷值。",
            impact="多数训练与评估算法不能处理无穷标签。",
            recommendation="追查计算来源并用业务上有效的有限值修复。",
            metric_name="non_finite_count",
            metric_value=count,
            affected_rows=count,
            affected_ratio=ratio(count, len(target)),
            evidence=row_references(
                context, role, frame, frame.index[mask], column=str(target.name)
            ),
        )
    ]


def target_extreme_skew(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    role, _frame, target = _target_data(context)
    numeric = pd.to_numeric(target, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
    if len(numeric) < 3:
        return []
    skew_value: Any = numeric.skew()
    skew = float(skew_value)
    threshold = context.config.thresholds.target_extreme_skew
    p99 = float(numeric.quantile(0.99))
    maximum = float(numeric.max())
    far_above = p99 > 0 and maximum > p99 * 10
    if math.isfinite(skew) and abs(skew) < threshold and not far_above:
        return []
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[role],
            columns=[str(target.name)],
            summary=f"回归目标偏度为 {skew:.2f}，最大值/P99={ratio(maximum, p99):.2f}。",
            impact="强偏态可能使均方误差等目标被少数极端样本主导。",
            recommendation="结合业务分布确认，必要时评估稳健损失或目标变换。",
            limitation="统计偏态不是数据错误。",
            metric_name="target_skew",
            metric_value=skew,
            threshold=threshold,
        )
    ]


def exact_duplicate_rows(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    threshold = context.config.thresholds.duplicate_high_ratio
    for role in _roles(context):
        frame = context.datasets[role].frame
        columns = [
            str(column)
            for column in frame.columns
            if str(column) not in context.config.column_roles.ignored
        ]
        if not columns:
            continue
        duplicates = frame.duplicated(subset=columns, keep="first")
        count = int(duplicates.sum())
        if not count:
            continue
        duplicate_ratio = ratio(count, len(frame))
        findings.append(
            make_finding(
                context,
                definition,
                dataset_roles=[role],
                columns=columns,
                severity=Severity.HIGH if duplicate_ratio >= threshold else Severity.MEDIUM,
                summary=f"{role.value} 有 {count} 行额外完全重复记录，占 {duplicate_ratio:.2%}。",
                impact="重复观测可能放大特定样本权重并污染划分。",
                recommendation="确认重复是否具有业务含义；不要在未确认前自动删除。",
                metric_name="duplicate_row_ratio",
                metric_value=duplicate_ratio,
                threshold=threshold,
                affected_rows=count,
                affected_ratio=duplicate_ratio,
                evidence=row_references(context, role, frame, frame.index[duplicates]),
            )
        )
    return findings


def conflicting_duplicate_features(
    context: RuleContext, definition: RuleDefinition
) -> list[Finding]:
    role, frame, target = _target_data(context)
    features = _feature_columns(context, frame)
    if not features:
        raise RuleSkip(RuleExecutionStatus.SKIPPED_DEPENDENCY, "没有可比较的特征列")
    valid = target.notna()
    working = frame.loc[valid, [*features, str(target.name)]]
    if working.empty:
        return []
    conflicts = (
        working.groupby(features, dropna=False, sort=False)[str(target.name)].transform("nunique")
        > 1
    )
    count = int(conflicts.sum())
    if not count:
        return []
    conflict_groups = int(
        working.loc[conflicts].groupby(features, dropna=False, sort=False).ngroups
    )
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[role],
            columns=features,
            summary=f"发现 {conflict_groups} 组相同特征对应多个目标，共影响 {count} 行。",
            impact="这可能表示标签噪声、遗漏关键特征或重复记录错误。",
            recommendation="按稳定业务键回查标签和特征生成过程。",
            limitation="回归目标使用精确差异判断，业务容差需通过自定义约束补充。",
            metric_name="conflicting_feature_groups",
            metric_value=conflict_groups,
            affected_rows=count,
            affected_ratio=ratio(count, len(frame)),
            evidence=row_references(context, role, frame, working.index[conflicts]),
        )
    ]


def configured_id_not_unique(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    ids = context.config.column_roles.ids
    if not ids:
        raise RuleSkip(RuleExecutionStatus.SKIPPED_DEPENDENCY, "未配置 ID 列")
    findings = []
    for role in _roles(context):
        frame = context.datasets[role].frame
        available = [column for column in ids if column in frame.columns]
        if len(available) != len(ids):
            continue
        null_mask = frame[available].isna().any(axis=1)
        duplicate_mask = frame.duplicated(subset=available, keep=False)
        affected = null_mask | duplicate_mask
        count = int(affected.sum())
        if count:
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[role],
                    columns=available,
                    summary=(
                        f"配置 ID 有 {int(duplicate_mask.sum())} 行重复、"
                        f"{int(null_mask.sum())} 行含空值。"
                    ),
                    impact="记录键不能稳定定位样本或支持可靠复检。",
                    recommendation="确认组合键定义并修复重复或空键。",
                    metric_name="invalid_id_rows",
                    metric_value=count,
                    affected_rows=count,
                    affected_ratio=ratio(count, len(frame)),
                    evidence=row_references(context, role, frame, frame.index[affected]),
                )
            )
    return findings


def identifier_like_feature(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    explicit_ids = set(context.config.column_roles.ids)
    ignored = set(context.config.column_roles.ignored)
    target = context.config.column_roles.target
    for role, profile in context.profiles.profiles.items():
        for column, item in profile.column_profiles.items():
            if column in explicit_ids or column in ignored or column == target:
                continue
            if (
                item.unique_ratio >= context.config.thresholds.identifier_unique_ratio
                and item.inferred_type is SemanticType.IDENTIFIER
            ):
                findings.append(
                    make_finding(
                        context,
                        definition,
                        dataset_roles=[role],
                        columns=[column],
                        summary=f"列 {column!r} 的唯一率为 {item.unique_ratio:.2%}，像记录标识符。",
                        impact="高唯一标识符可能让模型记忆样本而非学习可泛化关系。",
                        recommendation="确认该列是否应声明为 ID 并从模型特征中排除。",
                        limitation="高基数连续变量可能被误判，需要人工确认。",
                        metric_name="unique_ratio",
                        metric_value=item.unique_ratio,
                        threshold=context.config.thresholds.identifier_unique_ratio,
                        requires_user_confirmation=True,
                    )
                )
    return findings


def high_cardinality_categorical(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    thresholds = context.config.thresholds
    excluded = {
        context.config.column_roles.target,
        *context.config.column_roles.ids,
        *context.config.column_roles.ignored,
    }
    supported = {SemanticType.CATEGORICAL, SemanticType.FREE_TEXT, SemanticType.IDENTIFIER}
    for role, profile in context.profiles.profiles.items():
        for column, item in profile.column_profiles.items():
            if column in excluded or item.inferred_type not in supported:
                continue
            if (
                item.unique_count >= thresholds.high_cardinality_min_unique
                and item.unique_ratio >= thresholds.high_cardinality_unique_ratio
            ):
                findings.append(
                    make_finding(
                        context,
                        definition,
                        dataset_roles=[role],
                        columns=[column],
                        summary=(
                            f"列 {column!r} 有 {item.unique_count} 个非空唯一值，"
                            f"唯一率 {item.unique_ratio:.2%}。"
                        ),
                        impact="普通独热编码可能产生高维稀疏特征并过拟合。",
                        recommendation="确认它是 ID、自由文本还是需要专门编码的类别。",
                        metric_name="unique_ratio",
                        metric_value=item.unique_ratio,
                        threshold={
                            "min_unique": thresholds.high_cardinality_min_unique,
                            "unique_ratio": thresholds.high_cardinality_unique_ratio,
                        },
                    )
                )
    return findings


def all_missing_column(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    excluded = set(context.config.column_roles.ignored)
    for role, profile in context.profiles.profiles.items():
        for column, item in profile.column_profiles.items():
            if column not in excluded and item.missing_ratio == 1:
                findings.append(
                    make_finding(
                        context,
                        definition,
                        dataset_roles=[role],
                        columns=[column],
                        summary=f"列 {column!r} 全部为空。",
                        impact="该列不提供任何可学习信息。",
                        recommendation="核对抽取逻辑；确认后从建模输入移除或恢复数据。",
                        metric_name="missing_ratio",
                        metric_value=1.0,
                        threshold=1.0,
                        affected_rows=profile.rows,
                        affected_ratio=1.0 if profile.rows else 0.0,
                    )
                )
    return findings


def high_missing_column(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    thresholds = context.config.thresholds
    excluded = {context.config.column_roles.target, *context.config.column_roles.ignored}
    for role, profile in context.profiles.profiles.items():
        for column, item in profile.column_profiles.items():
            if column in excluded or item.missing_ratio >= 1:
                continue
            severity = None
            threshold = None
            if item.missing_ratio >= thresholds.high_missing_high_ratio:
                severity, threshold = Severity.HIGH, thresholds.high_missing_high_ratio
            elif item.missing_ratio >= thresholds.high_missing_medium_ratio:
                severity, threshold = Severity.MEDIUM, thresholds.high_missing_medium_ratio
            elif item.missing_ratio >= thresholds.high_missing_low_ratio:
                severity, threshold = Severity.LOW, thresholds.high_missing_low_ratio
            if severity is not None:
                findings.append(
                    make_finding(
                        context,
                        definition,
                        dataset_roles=[role],
                        columns=[column],
                        severity=severity,
                        summary=f"列 {column!r} 缺失率为 {item.missing_ratio:.2%}。",
                        impact="高缺失可能降低有效样本量并引入采集偏差。",
                        recommendation="先理解缺失机制；填补参数只能在训练数据拟合。",
                        metric_name="missing_ratio",
                        metric_value=item.missing_ratio,
                        threshold=threshold,
                        affected_rows=item.missing_count,
                        affected_ratio=item.missing_ratio,
                    )
                )
    return findings


def empty_string_not_null(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    for role, profile in context.profiles.profiles.items():
        frame = context.datasets[role].frame
        for column, item in profile.column_profiles.items():
            if not item.has_empty_string:
                continue
            strings = frame[column].dropna().astype("string")
            mask = frame[column].notna() & frame[column].astype("string").str.fullmatch(
                r"\s*", na=False
            )
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[role],
                    columns=[column],
                    summary=f"列 {column!r} 有 {item.empty_string_count} 个空字符串或纯空白值。",
                    impact="空值语义不一致会让缺失统计和特征编码失真。",
                    recommendation="统一空值语义，并在修复前保留原始映射。",
                    metric_name="empty_string_count",
                    metric_value=item.empty_string_count,
                    affected_rows=item.empty_string_count,
                    affected_ratio=ratio(item.empty_string_count, len(strings)),
                    evidence=row_references(context, role, frame, frame.index[mask], column=column),
                )
            )
    return findings


def constant_feature(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    excluded = {context.config.column_roles.target, *context.config.column_roles.ignored}
    for role, profile in context.profiles.profiles.items():
        for column, item in profile.column_profiles.items():
            if column not in excluded and item.unique_count <= 1 and item.non_null_count:
                findings.append(
                    make_finding(
                        context,
                        definition,
                        dataset_roles=[role],
                        columns=[column],
                        summary=f"特征 {column!r} 的非空唯一值数量为 {item.unique_count}。",
                        impact="常量特征不提供区分信息。",
                        recommendation="确认生成逻辑后从建模特征中移除。",
                        metric_name="unique_count",
                        metric_value=item.unique_count,
                        threshold=1,
                    )
                )
    return findings


def near_constant_feature(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    thresholds = context.config.thresholds
    excluded = {context.config.column_roles.target, *context.config.column_roles.ignored}
    for role, profile in context.profiles.profiles.items():
        for column, item in profile.column_profiles.items():
            if column in excluded or item.non_null_count < 100 or item.unique_count <= 1:
                continue
            top_ratio = item.top_values_masked[0].ratio if item.top_values_masked else 0.0
            severity = None
            threshold = None
            if top_ratio >= thresholds.near_constant_medium_ratio:
                severity, threshold = Severity.MEDIUM, thresholds.near_constant_medium_ratio
            elif top_ratio >= thresholds.near_constant_low_ratio:
                severity, threshold = Severity.LOW, thresholds.near_constant_low_ratio
            if severity is not None:
                findings.append(
                    make_finding(
                        context,
                        definition,
                        dataset_roles=[role],
                        columns=[column],
                        severity=severity,
                        summary=f"特征 {column!r} 的最高频值占 {top_ratio:.2%}。",
                        impact="近常量特征通常信息量有限，并可能造成数值不稳定。",
                        recommendation="结合业务和验证结果确认是否保留。",
                        metric_name="top_value_ratio",
                        metric_value=top_ratio,
                        threshold=threshold,
                    )
                )
    return findings


def _mixed_type_ratios(series: pd.Series) -> dict[str, float]:
    strings = series.dropna().astype("string").str.strip()
    if strings.empty:
        return {"numeric": 0.0, "datetime": 0.0, "text": 0.0}
    numeric = pd.to_numeric(strings, errors="coerce").notna()
    date_like = strings.str.fullmatch(
        r"(?:\d{4}[-/]\d{1,2}[-/]\d{1,2})(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?",
        na=False,
    )
    date_only = date_like & ~numeric
    text = ~(numeric | date_only)
    denominator = len(strings)
    return {
        "numeric": ratio(int(numeric.sum()), denominator),
        "datetime": ratio(int(date_only.sum()), denominator),
        "text": ratio(int(text.sum()), denominator),
    }


def mixed_semantic_types(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    threshold = context.config.thresholds.mixed_type_minority_ratio
    numeric_roles = set(context.config.column_roles.numeric_overrides)
    date_roles = {
        *context.config.column_roles.datetime_overrides,
        *([context.config.column_roles.time] if context.config.column_roles.time else []),
    }
    for role in _roles(context):
        frame = context.datasets[role].frame
        for column in frame.columns:
            name = str(column)
            if not pd.api.types.is_object_dtype(frame[column]) and not pd.api.types.is_string_dtype(
                frame[column]
            ):
                continue
            ratios = _mixed_type_ratios(frame[column])
            present = [value for value in ratios.values() if value > 0]
            if len(present) < 2 or min(present) < threshold:
                continue
            severity = (
                Severity.HIGH if name in numeric_roles or name in date_roles else Severity.MEDIUM
            )
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[role],
                    columns=[name],
                    severity=severity,
                    summary=(
                        f"列 {name!r} 混合数值 {ratios['numeric']:.1%}、"
                        f"日期 {ratios['datetime']:.1%}、文本 {ratios['text']:.1%}。"
                    ),
                    impact="混合语义会导致隐式类型转换、缺失和排序行为不一致。",
                    recommendation="明确列语义，清理格式后进行显式类型转换。",
                    limitation="类型判断基于保守模式，不展示原始值。",
                    metric_name="minority_type_ratio",
                    metric_value=min(present),
                    threshold=threshold,
                    evidence=[
                        _aggregate(
                            role,
                            "语义类型占比",
                            column=name,
                            metadata={key: round(value, 6) for key, value in ratios.items()},
                        )
                    ],
                )
            )
    return findings


def numeric_stored_as_text(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    threshold = context.config.thresholds.numeric_parse_ratio
    for role, profile in context.profiles.profiles.items():
        for column, item in profile.column_profiles.items():
            parse_rate = item.parse_rates.get("numeric", 0.0)
            if item.inferred_type is SemanticType.NUMERIC_TEXT and parse_rate >= threshold:
                findings.append(
                    make_finding(
                        context,
                        definition,
                        dataset_roles=[role],
                        columns=[column],
                        summary=f"列 {column!r} 以文本存储，数值解析率 {parse_rate:.2%}。",
                        impact="格式符号和隐式转换可能改变数值或制造缺失。",
                        recommendation="统一小数点、千分位和缺失符号后显式转换。",
                        metric_name="numeric_parse_ratio",
                        metric_value=parse_rate,
                        threshold=threshold,
                    )
                )
    return findings


def datetime_stored_as_text(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    threshold = context.config.thresholds.datetime_parse_ratio
    time_column = context.config.column_roles.time
    for role, profile in context.profiles.profiles.items():
        for column, item in profile.column_profiles.items():
            parse_rate = item.parse_rates.get("datetime", 0.0)
            declared_time = column == time_column
            is_candidate = item.inferred_type is SemanticType.DATETIME_TEXT
            if not is_candidate and not (declared_time and item.raw_dtype in {"object", "string"}):
                continue
            if parse_rate >= threshold or declared_time:
                findings.append(
                    make_finding(
                        context,
                        definition,
                        dataset_roles=[role],
                        columns=[column],
                        severity=(
                            Severity.HIGH if declared_time and parse_rate < 1 else Severity.LOW
                        ),
                        confidence=item.type_confidence,
                        summary=f"列 {column!r} 以文本存储，稳定日期解析率 {parse_rate:.2%}。",
                        impact="歧义格式或失败值会破坏时间排序和时间划分。",
                        recommendation="确认单一日期格式和时区后显式转换。",
                        limitation="不逐值猜测多个歧义日期格式。",
                        metric_name="datetime_parse_ratio",
                        metric_value=parse_rate,
                        threshold=threshold,
                    )
                )
    return findings


def infinite_values(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    target = context.config.column_roles.target
    for role, profile in context.profiles.profiles.items():
        for column, item in profile.column_profiles.items():
            if column != target and item.has_infinite:
                findings.append(
                    make_finding(
                        context,
                        definition,
                        dataset_roles=[role],
                        columns=[column],
                        summary=f"数值特征 {column!r} 包含 {item.infinite_count} 个无穷值。",
                        impact="多数预处理器和模型不能接受正/负无穷。",
                        recommendation="追查除零或溢出来源，使用业务有效的有限值修复。",
                        metric_name="infinite_count",
                        metric_value=item.infinite_count,
                        affected_rows=item.infinite_count,
                        affected_ratio=ratio(item.infinite_count, profile.rows),
                    )
                )
    return findings


def leading_trailing_whitespace(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    threshold = context.config.thresholds.whitespace_ratio
    for role in _roles(context):
        frame = context.datasets[role].frame
        for column in frame.columns:
            series = frame[column]
            if not (pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series)):
                continue
            strings = series.dropna().astype("string")
            if strings.empty:
                continue
            changed = strings.ne(strings.str.strip())
            count = int(changed.sum())
            changed_ratio = ratio(count, len(strings))
            if changed_ratio >= threshold:
                findings.append(
                    make_finding(
                        context,
                        definition,
                        dataset_roles=[role],
                        columns=[str(column)],
                        summary=f"列 {str(column)!r} 有 {changed_ratio:.2%} 的值含首尾空白。",
                        impact="视觉相同的类别可能被编码为不同值。",
                        recommendation="在保留原始映射的前提下统一首尾空白。",
                        metric_name="whitespace_ratio",
                        metric_value=changed_ratio,
                        threshold=threshold,
                        affected_rows=count,
                        affected_ratio=changed_ratio,
                        evidence=row_references(
                            context,
                            role,
                            frame,
                            strings.index[changed],
                            column=str(column),
                        ),
                    )
                )
    return findings


def category_canonical_collision(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    for role in _roles(context):
        frame = context.datasets[role].frame
        for column in frame.columns:
            series = frame[column]
            if not (pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series)):
                continue
            strings = series.dropna().astype("string")
            if strings.empty:
                continue
            canonical = strings.map(lambda value: unicodedata.normalize("NFKC", value).strip())
            pairs = pd.DataFrame({"raw": strings, "canonical": canonical})
            groups = pairs.groupby("canonical", dropna=False)["raw"].nunique()
            collisions = int((groups > 1).sum())
            if collisions:
                findings.append(
                    make_finding(
                        context,
                        definition,
                        dataset_roles=[role],
                        columns=[str(column)],
                        summary=f"列 {str(column)!r} 有 {collisions} 组规范化类别冲突。",
                        impact="等价书写可能被当作不同类别，造成稀疏和漂移假象。",
                        recommendation="人工确认类别语义后建立显式规范化映射。",
                        limitation="不对中文或专有名词执行强制大小写合并。",
                        metric_name="canonical_collision_groups",
                        metric_value=collisions,
                    )
                )
    return findings


def potential_sensitive_column(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    findings = []
    for role, profile in context.profiles.profiles.items():
        for column, item in profile.column_profiles.items():
            if item.sensitive_kind:
                findings.append(
                    make_finding(
                        context,
                        definition,
                        dataset_roles=[role],
                        columns=[column],
                        severity=Severity.HIGH if context.config.service_mode else Severity.MEDIUM,
                        summary=f"列 {column!r} 可能包含 {item.sensitive_kind} 类型敏感信息。",
                        impact="敏感数据可能超出建模必要范围并带来隐私风险。",
                        recommendation=(
                            "在商业服务流程中先脱敏或停止处理。"
                            if context.config.service_mode
                            else "确认最小必要性，并保持本地、脱敏处理。"
                        ),
                        limitation="仅报告类型和数量，不输出原始敏感值。",
                        metric_name="sensitive_kind",
                        metric_value=item.sensitive_kind,
                        requires_user_confirmation=True,
                    )
                )
    return findings


CORE_EVALUATORS = {
    "DR-PF-001": survived_preflight,
    "DR-PF-002": survived_preflight,
    "DR-PF-003": survived_preflight,
    "DR-PF-004": survived_preflight,
    "DR-PF-005": survived_preflight,
    "DR-PF-006": survived_preflight,
    "DR-ST-001": dataset_has_no_rows,
    "DR-ST-002": duplicate_column_names,
    "DR-ST-003": blank_column_names,
    "DR-ST-004": normalized_column_collision,
    "DR-ST-005": very_small_dataset,
    "DR-ST-006": high_dimension_low_sample,
    "DR-ST-007": xlsx_unevaluated_formula,
    "DR-TG-001": target_not_configured,
    "DR-TG-002": target_column_missing,
    "DR-TG-003": target_all_missing,
    "DR-TG-004": target_partially_missing,
    "DR-TG-005": target_constant,
    "DR-TG-006": classification_target_cardinality,
    "DR-TG-007": class_imbalance,
    "DR-TG-008": regression_target_non_numeric,
    "DR-TG-009": regression_target_non_finite,
    "DR-TG-010": target_extreme_skew,
    "DR-DP-001": exact_duplicate_rows,
    "DR-DP-002": conflicting_duplicate_features,
    "DR-ID-001": configured_id_not_unique,
    "DR-ID-002": identifier_like_feature,
    "DR-ID-003": high_cardinality_categorical,
    "DR-MS-001": all_missing_column,
    "DR-MS-002": high_missing_column,
    "DR-MS-003": empty_string_not_null,
    "DR-VL-001": constant_feature,
    "DR-VL-002": near_constant_feature,
    "DR-TY-001": mixed_semantic_types,
    "DR-TY-002": numeric_stored_as_text,
    "DR-TY-003": datetime_stored_as_text,
    "DR-TY-004": infinite_values,
    "DR-TY-005": leading_trailing_whitespace,
    "DR-TY-006": category_canonical_collision,
    "DR-TY-007": potential_sensitive_column,
}
