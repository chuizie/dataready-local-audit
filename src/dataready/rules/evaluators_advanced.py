"""Train/test, leakage, drift and statistical P0 evaluators."""

from __future__ import annotations

import math
from itertools import combinations
from typing import Any

import numpy as np
import pandas as pd

from dataready.models import (
    Confidence,
    DatasetRole,
    Finding,
    RuleExecutionStatus,
    SemanticType,
    Severity,
    SplitStrategy,
    TaskType,
)
from dataready.rules.base import RuleContext, RuleDefinition, RuleSkip
from dataready.rules.helpers import make_finding, ratio, row_references

NUMERIC_TYPES = {SemanticType.INTEGER, SemanticType.FLOAT, SemanticType.NUMERIC_TEXT}
DATE_TYPES = {SemanticType.DATETIME, SemanticType.DATETIME_TEXT}
CATEGORICAL_TYPES = {
    SemanticType.BOOLEAN,
    SemanticType.CATEGORICAL,
    SemanticType.IDENTIFIER,
}


def _train_test(context: RuleContext) -> tuple[pd.DataFrame, pd.DataFrame]:
    try:
        return (
            context.datasets[DatasetRole.TRAIN].frame,
            context.datasets[DatasetRole.TEST].frame,
        )
    except KeyError as exc:
        raise RuleSkip(
            RuleExecutionStatus.SKIPPED_NOT_APPLICABLE,
            "仅适用于 train_test 模式",
        ) from exc


def _common_features(context: RuleContext, train: pd.DataFrame, test: pd.DataFrame) -> list[str]:
    excluded = {
        context.config.column_roles.target,
        *context.config.column_roles.ignored,
        *context.config.column_roles.ids,
    }
    return [
        str(column)
        for column in train.columns
        if str(column) in test.columns and str(column) not in excluded
    ]


def _normalized_scalar(value: Any) -> tuple[str, Any]:
    try:
        missing = bool(pd.isna(value))
    except (TypeError, ValueError):
        missing = False
    if missing:
        return ("missing", None)
    if isinstance(value, pd.Timestamp):
        return ("timestamp", value.isoformat())
    return (type(value).__name__, value)


def _row_key(values: tuple[Any, ...]) -> tuple[tuple[str, Any], ...]:
    return tuple(_normalized_scalar(value) for value in values)


def _exact_overlap_count(left: pd.DataFrame, right: pd.DataFrame, columns: list[str]) -> int:
    """Use hashes only as candidates, then compare exact type-aware row tuples."""

    if left.empty or right.empty or not columns:
        return 0
    left_hash = pd.util.hash_pandas_object(left[columns], index=False)
    right_hash = pd.util.hash_pandas_object(right[columns], index=False)
    candidate_hashes = set(left_hash).intersection(set(right_hash))
    if not candidate_hashes:
        return 0
    left_candidates = left.loc[left_hash.isin(candidate_hashes), columns]
    right_candidates = right.loc[right_hash.isin(candidate_hashes), columns]
    if len(left_candidates) <= len(right_candidates):
        small, large = left_candidates, right_candidates
    else:
        small, large = right_candidates, left_candidates
    large_keys = {_row_key(tuple(row)) for row in large.itertuples(index=False, name=None)}
    return sum(
        _row_key(tuple(row)) in large_keys for row in small.itertuples(index=False, name=None)
    )


def train_test_schema_missing(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    train, test = _train_test(context)
    excluded = {context.config.column_roles.target}
    train_features = {str(column) for column in train.columns if str(column) not in excluded}
    missing = sorted(train_features.difference(map(str, test.columns)))
    if not missing:
        return []
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[DatasetRole.TRAIN, DatasetRole.TEST],
            columns=missing,
            summary=f"测试集缺少 {len(missing)} 个训练特征列。",
            impact="模型输入 schema 不一致，测试数据无法按训练管道转换。",
            recommendation="恢复缺失列或确认训练特征契约后重新导出测试集。",
            metric_name="missing_test_feature_count",
            metric_value=len(missing),
        )
    ]


def train_test_extra_column(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    train, test = _train_test(context)
    excluded = {
        context.config.column_roles.target,
        *context.config.column_roles.ignored,
    }
    train_columns = set(map(str, train.columns))
    extra = sorted(
        str(column)
        for column in test.columns
        if str(column) not in train_columns and str(column) not in excluded
    )
    if not extra:
        return []
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[DatasetRole.TRAIN, DatasetRole.TEST],
            columns=extra,
            summary=f"测试集有 {len(extra)} 个训练集不存在的额外列。",
            impact="额外列可能是后验字段、提交模板字段或无关输入。",
            recommendation="确认用途并确保模型管道只消费训练时定义的特征。",
            metric_name="extra_test_column_count",
            metric_value=len(extra),
        )
    ]


def _types_compatible(left: SemanticType, right: SemanticType) -> bool:
    if left == right:
        return True
    if left in NUMERIC_TYPES and right in NUMERIC_TYPES:
        return True
    return left in DATE_TYPES and right in DATE_TYPES


def train_test_type_mismatch(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    train_profile = context.profiles.profiles[DatasetRole.TRAIN]
    test_profile = context.profiles.profiles[DatasetRole.TEST]
    columns = sorted(
        set(train_profile.column_profiles).intersection(test_profile.column_profiles)
        - {context.config.column_roles.target}
    )
    findings: list[Finding] = []
    for column in columns:
        train_type = train_profile.column_profiles[column].inferred_type
        test_type = test_profile.column_profiles[column].inferred_type
        if not _types_compatible(train_type, test_type):
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[DatasetRole.TRAIN, DatasetRole.TEST],
                    columns=[column],
                    summary=(
                        f"列 {column!r} 在 train 为 {train_type.value}，"
                        f"在 test 为 {test_type.value}。"
                    ),
                    impact="同一转换器可能在测试集失败或产生不同语义。",
                    recommendation="统一两侧格式和类型，并只在训练集拟合转换规则。",
                    metric_name="semantic_type_mismatch",
                    metric_value=f"{train_type.value}->{test_type.value}",
                )
            )
    return findings


def train_test_full_row_overlap(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    train, test = _train_test(context)
    columns = _common_features(context, train, test)
    if not columns:
        raise RuleSkip(RuleExecutionStatus.SKIPPED_DEPENDENCY, "没有公共特征列")
    count = _exact_overlap_count(train, test, columns)
    if not count:
        return []
    overlap_ratio = ratio(count, min(len(train), len(test)))
    thresholds = context.config.thresholds
    blocker = (
        overlap_ratio >= thresholds.train_test_overlap_blocker_ratio
        or count >= thresholds.train_test_overlap_blocker_count
    )
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[DatasetRole.TRAIN, DatasetRole.TEST],
            columns=columns,
            severity=Severity.BLOCKER if blocker else Severity.HIGH,
            summary=f"train/test 在公共特征上精确重叠 {count} 行，占较小集合 {overlap_ratio:.2%}。",
            impact="相同观测跨集合会造成评估泄漏和指标虚高。",
            recommendation="按稳定实体或记录键重新划分，并在复检中确认重叠归零。",
            metric_name="overlap_ratio",
            metric_value=overlap_ratio,
            threshold={
                "ratio": thresholds.train_test_overlap_blocker_ratio,
                "count": thresholds.train_test_overlap_blocker_count,
            },
            affected_rows=count,
            affected_ratio=overlap_ratio,
        )
    ]


def _key_set(frame: pd.DataFrame, columns: list[str]) -> set[tuple[tuple[str, Any], ...]]:
    return {
        _row_key(tuple(row))
        for row in frame[columns].drop_duplicates().itertuples(index=False, name=None)
    }


def train_test_id_overlap(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    train, test = _train_test(context)
    columns = context.config.column_roles.ids
    if not columns or any(
        column not in train.columns or column not in test.columns for column in columns
    ):
        raise RuleSkip(RuleExecutionStatus.SKIPPED_DEPENDENCY, "未配置两侧均存在的 ID 列")
    overlap = _key_set(train, columns).intersection(_key_set(test, columns))
    if not overlap:
        return []
    severity = (
        Severity.BLOCKER if context.config.split.expected_entity_disjoint else Severity.MEDIUM
    )
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[DatasetRole.TRAIN, DatasetRole.TEST],
            columns=columns,
            severity=severity,
            summary=f"train/test 有 {len(overlap)} 个重叠实体键。",
            impact="同一实体跨集合可能泄漏个体特征，是否违规取决于任务定义。",
            recommendation="确认实体是否应互斥；需要互斥时按组合 ID 重新划分。",
            metric_name="overlapping_id_count",
            metric_value=len(overlap),
            requires_user_confirmation=not context.config.split.expected_entity_disjoint,
        )
    ]


def train_test_group_overlap(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    train, test = _train_test(context)
    columns = context.config.column_roles.groups
    required = (
        context.config.split.expected_group_disjoint
        or context.config.split.strategy is SplitStrategy.GROUP
    )
    if not required:
        raise RuleSkip(RuleExecutionStatus.SKIPPED_NOT_APPLICABLE, "项目未声明组互斥")
    if not columns or any(
        column not in train.columns or column not in test.columns for column in columns
    ):
        raise RuleSkip(RuleExecutionStatus.SKIPPED_DEPENDENCY, "缺少 group 列")
    overlap = _key_set(train, columns).intersection(_key_set(test, columns))
    if not overlap:
        return []
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[DatasetRole.TRAIN, DatasetRole.TEST],
            columns=columns,
            summary=f"train/test 有 {len(overlap)} 个重叠组键。",
            impact="组内相关样本跨集合会使泛化评估偏乐观。",
            recommendation="以完整组合组键重新划分并复检。",
            metric_name="overlapping_group_count",
            metric_value=len(overlap),
        )
    ]


def time_split_order_violation(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    train, test = _train_test(context)
    required = (
        context.config.split.strategy is SplitStrategy.TIME
        or context.config.split.train_before_test
    )
    if not required:
        raise RuleSkip(RuleExecutionStatus.SKIPPED_NOT_APPLICABLE, "项目未声明时间划分")
    column = context.config.column_roles.time
    if not column or column not in train.columns or column not in test.columns:
        raise RuleSkip(RuleExecutionStatus.SKIPPED_DEPENDENCY, "缺少两侧时间列")
    train_time = pd.to_datetime(train[column], errors="coerce", utc=True).dropna()
    test_time = pd.to_datetime(test[column], errors="coerce", utc=True).dropna()
    if train_time.empty or test_time.empty:
        raise RuleSkip(RuleExecutionStatus.SKIPPED_DEPENDENCY, "没有可比较的有效时间")
    train_max = train_time.max()
    test_min = test_time.min()
    violation = (
        train_max > test_min
        if context.config.split.allow_equal_time_boundary
        else train_max >= test_min
    )
    if not violation:
        return []
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[DatasetRole.TRAIN, DatasetRole.TEST],
            columns=[column],
            summary="训练集最大时间不早于测试集最小时间。",
            impact="未来信息可能进入训练集，导致时间外推评估失真。",
            recommendation="按已确认的时间边界重新划分，并处理边界相等策略。",
            metric_name="time_order_violation",
            metric_value=True,
        )
    ]


def unseen_test_categories(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    train, test = _train_test(context)
    train_profile = context.profiles.profiles[DatasetRole.TRAIN]
    test_profile = context.profiles.profiles[DatasetRole.TEST]
    findings: list[Finding] = []
    threshold = context.config.thresholds.unseen_category_high_ratio
    for column in _common_features(context, train, test):
        left_type = train_profile.column_profiles[column].inferred_type
        right_type = test_profile.column_profiles[column].inferred_type
        if left_type not in CATEGORICAL_TYPES or right_type not in CATEGORICAL_TYPES:
            continue
        train_values = set(train[column].dropna().tolist())
        non_null = test[column].notna()
        unseen = non_null & ~test[column].isin(train_values)
        count = int(unseen.sum())
        if not count:
            continue
        unseen_ratio = ratio(count, int(non_null.sum()))
        findings.append(
            make_finding(
                context,
                definition,
                dataset_roles=[DatasetRole.TRAIN, DatasetRole.TEST],
                columns=[column],
                severity=Severity.HIGH if unseen_ratio >= threshold else Severity.MEDIUM,
                summary=f"测试列 {column!r} 有 {unseen_ratio:.2%} 的非空行使用训练未见类别。",
                impact="编码器可能报错或把新类别错误映射。",
                recommendation="设计未知类别处理；不得用测试集反向拟合编码器。",
                metric_name="unseen_row_ratio",
                metric_value=unseen_ratio,
                threshold=threshold,
                affected_rows=count,
                affected_ratio=unseen_ratio,
                evidence=row_references(
                    context,
                    DatasetRole.TEST,
                    test,
                    test.index[unseen],
                    column=column,
                ),
            )
        )
    return findings


def missingness_drift(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    train_profile = context.profiles.profiles[DatasetRole.TRAIN]
    test_profile = context.profiles.profiles[DatasetRole.TEST]
    thresholds = context.config.thresholds
    findings: list[Finding] = []
    for column in sorted(
        set(train_profile.column_profiles).intersection(test_profile.column_profiles)
    ):
        delta = abs(
            train_profile.column_profiles[column].missing_ratio
            - test_profile.column_profiles[column].missing_ratio
        )
        severity = None
        threshold = None
        if delta >= thresholds.missingness_drift_high_delta:
            severity, threshold = Severity.HIGH, thresholds.missingness_drift_high_delta
        elif delta >= thresholds.missingness_drift_medium_delta:
            severity, threshold = Severity.MEDIUM, thresholds.missingness_drift_medium_delta
        if severity is not None:
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[DatasetRole.TRAIN, DatasetRole.TEST],
                    columns=[column],
                    severity=severity,
                    summary=f"列 {column!r} 的 train/test 缺失率相差 {delta:.2%}。",
                    impact="采集或样本机制变化可能使训练分布不能代表测试分布。",
                    recommendation="回查两侧采集与连接过程，并在训练内拟合缺失处理。",
                    metric_name="missingness_delta",
                    metric_value=delta,
                    threshold=threshold,
                )
            )
    return findings


def _psi(train: pd.Series, test: pd.Series) -> tuple[float, int] | None:
    left = pd.to_numeric(train, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
    right = pd.to_numeric(test, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
    if len(left) < 30 or len(right) < 30:
        return None
    edges = np.unique(left.quantile(np.linspace(0, 1, 11)).to_numpy(dtype=float))
    if len(edges) < 3:
        return None
    edges[0], edges[-1] = -np.inf, np.inf
    train_count, _ = np.histogram(left.to_numpy(dtype=float), bins=edges)
    test_count, _ = np.histogram(right.to_numpy(dtype=float), bins=edges)
    epsilon = 1e-6
    train_pct = np.maximum(train_count / train_count.sum(), epsilon)
    test_pct = np.maximum(test_count / test_count.sum(), epsilon)
    value = float(np.sum((test_pct - train_pct) * np.log(test_pct / train_pct)))
    return value, min(len(left), len(right))


def numeric_distribution_drift(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    train, test = _train_test(context)
    train_profile = context.profiles.profiles[DatasetRole.TRAIN]
    test_profile = context.profiles.profiles[DatasetRole.TEST]
    thresholds = context.config.thresholds
    findings: list[Finding] = []
    for column in _common_features(context, train, test):
        if (
            train_profile.column_profiles[column].inferred_type not in NUMERIC_TYPES
            or test_profile.column_profiles[column].inferred_type not in NUMERIC_TYPES
        ):
            continue
        result = _psi(train[column], test[column])
        if result is None:
            continue
        psi, sample_size = result
        severity = None
        threshold = None
        if psi >= thresholds.psi_high:
            severity, threshold = Severity.HIGH, thresholds.psi_high
        elif psi >= thresholds.psi_medium:
            severity, threshold = Severity.MEDIUM, thresholds.psi_medium
        if severity is None:
            continue
        confidence = (
            Confidence.HIGH
            if sample_size >= 1000
            else Confidence.MEDIUM
            if sample_size >= 200
            else Confidence.LOW
        )
        findings.append(
            make_finding(
                context,
                definition,
                dataset_roles=[DatasetRole.TRAIN, DatasetRole.TEST],
                columns=[column],
                severity=severity,
                confidence=confidence,
                summary=f"数值列 {column!r} 的 PSI 为 {psi:.3f}。",
                impact="测试分布与训练分布存在明显偏移，模型表现可能下降。",
                recommendation="回查样本选择和采集变化，并使用时间外验证确认影响。",
                limitation="PSI 阈值是启发式，不等同业务故障。",
                metric_name="psi",
                metric_value=psi,
                threshold=threshold,
            )
        )
    return findings


def _js_distance(train: pd.Series, test: pd.Series) -> tuple[float, float, int] | None:
    left = train.dropna()
    right = test.dropna()
    if len(left) < 30 or len(right) < 30:
        return None
    counts = left.value_counts()
    keep = set(counts[counts >= max(2, int(len(left) * 0.01))].index.tolist())
    left_mapped = left.where(left.isin(keep), "__OTHER__")
    right_mapped = right.where(right.isin(keep), "__OTHER__")
    categories = sorted(
        set(left_mapped.tolist()).union(right_mapped.tolist()), key=lambda value: str(value)
    )
    p = left_mapped.value_counts(normalize=True).reindex(categories, fill_value=0).to_numpy(float)
    q = right_mapped.value_counts(normalize=True).reindex(categories, fill_value=0).to_numpy(float)
    epsilon = 1e-12
    p = (p + epsilon) / (p + epsilon).sum()
    q = (q + epsilon) / (q + epsilon).sum()
    midpoint = (p + q) / 2
    divergence = 0.5 * np.sum(p * np.log2(p / midpoint)) + 0.5 * np.sum(q * np.log2(q / midpoint))
    unseen = ratio(int((~right.isin(set(left.tolist()))).sum()), len(right))
    return float(math.sqrt(max(float(divergence), 0.0))), unseen, min(len(left), len(right))


def categorical_distribution_drift(
    context: RuleContext, definition: RuleDefinition
) -> list[Finding]:
    train, test = _train_test(context)
    train_profile = context.profiles.profiles[DatasetRole.TRAIN]
    test_profile = context.profiles.profiles[DatasetRole.TEST]
    thresholds = context.config.thresholds
    findings: list[Finding] = []
    for column in _common_features(context, train, test):
        if (
            train_profile.column_profiles[column].inferred_type not in CATEGORICAL_TYPES
            or test_profile.column_profiles[column].inferred_type not in CATEGORICAL_TYPES
        ):
            continue
        result = _js_distance(train[column], test[column])
        if result is None:
            continue
        distance, unseen_ratio, sample_size = result
        severity = None
        threshold = None
        if distance >= thresholds.js_high:
            severity, threshold = Severity.HIGH, thresholds.js_high
        elif distance >= thresholds.js_medium:
            severity, threshold = Severity.MEDIUM, thresholds.js_medium
        if severity is None:
            continue
        confidence = (
            Confidence.HIGH
            if sample_size >= 1000
            else (Confidence.MEDIUM if sample_size >= 200 else Confidence.LOW)
        )
        findings.append(
            make_finding(
                context,
                definition,
                dataset_roles=[DatasetRole.TRAIN, DatasetRole.TEST],
                columns=[column],
                severity=severity,
                confidence=confidence,
                summary=(
                    f"类别列 {column!r} 的 Jensen-Shannon distance 为 {distance:.3f}，"
                    f"新类别行占 {unseen_ratio:.2%}。"
                ),
                impact="类别构成变化可能使训练模式不能代表测试数据。",
                recommendation="回查样本来源，并为未知类别设计训练期固定处理。",
                limitation="低频类别合并为 __OTHER__，使用以 2 为底的距离。",
                metric_name="js_distance",
                metric_value=distance,
                threshold=threshold,
            )
        )
    return findings


def feature_equals_target(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    role = DatasetRole.PRIMARY if DatasetRole.PRIMARY in context.datasets else DatasetRole.TRAIN
    frame = context.datasets[role].frame
    target_name = context.config.column_roles.target
    if target_name not in frame.columns:
        raise RuleSkip(RuleExecutionStatus.SKIPPED_DEPENDENCY, "缺少目标列")
    target = frame[target_name]
    excluded = {target_name, *context.config.column_roles.ids, *context.config.column_roles.ignored}
    findings: list[Finding] = []
    for column in frame.columns:
        name = str(column)
        if name in excluded:
            continue
        valid = frame[name].notna() & target.notna()
        if int(valid.sum()) < 2:
            continue
        left = frame.loc[valid, name]
        right = target.loc[valid]
        exact = left.reset_index(drop=True).equals(right.reset_index(drop=True))
        normalized = (
            left.astype("string")
            .reset_index(drop=True)
            .equals(right.astype("string").reset_index(drop=True))
        )
        if exact or normalized:
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[role],
                    columns=[name, target_name],
                    summary=f"特征 {name!r} 在双方非空行与目标列完全相同。",
                    impact="目标副本进入特征会形成直接泄漏，使评估失真。",
                    recommendation="从特征中排除并追查该字段生成过程，然后重新划分和复检。",
                    metric_name="equal_coverage",
                    metric_value=ratio(int(valid.sum()), int(target.notna().sum())),
                )
            )
    return findings


def _entropy(values: pd.Series) -> float:
    probabilities = values.value_counts(normalize=True).to_numpy(dtype=float)
    return float(-np.sum(probabilities * np.log2(probabilities))) if len(probabilities) else 0.0


def deterministic_target_mapping(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    role = DatasetRole.PRIMARY if DatasetRole.PRIMARY in context.datasets else DatasetRole.TRAIN
    frame = context.datasets[role].frame
    target_name = context.config.column_roles.target
    if target_name not in frame.columns:
        raise RuleSkip(RuleExecutionStatus.SKIPPED_DEPENDENCY, "缺少目标列")
    target = frame[target_name]
    base_entropy = _entropy(target.dropna())
    if base_entropy <= 0:
        return []
    thresholds = context.config.thresholds
    profile = context.profiles.profiles[role]
    excluded = {target_name, *context.config.column_roles.ids, *context.config.column_roles.ignored}
    findings: list[Finding] = []
    for column, item in profile.column_profiles.items():
        if (
            column in excluded
            or item.inferred_type not in CATEGORICAL_TYPES
            or item.unique_ratio >= 0.95
        ):
            continue
        valid = frame[column].notna() & target.notna()
        sample = frame.loc[valid, [column, target_name]]
        if len(sample) < thresholds.deterministic_mapping_min_rows:
            continue
        coverage = ratio(len(sample), int(target.notna().sum()))
        if coverage < thresholds.deterministic_mapping_coverage:
            continue
        conditional = sum(
            ratio(len(group), len(sample)) * _entropy(group[target_name])
            for _, group in sample.groupby(column, dropna=False, sort=False)
        )
        entropy_ratio = ratio(conditional, base_entropy)
        if entropy_ratio <= thresholds.deterministic_mapping_conditional_entropy_ratio:
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[role],
                    columns=[column, target_name],
                    summary=(
                        f"特征 {column!r} 对目标的条件熵比为 {entropy_ratio:.4f}，"
                        f"覆盖率 {coverage:.2%}。"
                    ),
                    impact="该特征几乎确定目标，可能是真实强特征，也可能是后验泄漏。",
                    recommendation="由领域人员核对字段可用时间和生成链路；确认后再决定保留。",
                    limitation="统计映射不能单独证明泄漏。",
                    metric_name="conditional_entropy_ratio",
                    metric_value=entropy_ratio,
                    threshold=thresholds.deterministic_mapping_conditional_entropy_ratio,
                    requires_user_confirmation=True,
                )
            )
    return findings


def extreme_target_correlation(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    role = DatasetRole.PRIMARY if DatasetRole.PRIMARY in context.datasets else DatasetRole.TRAIN
    frame = context.datasets[role].frame
    target_name = context.config.column_roles.target
    if target_name not in frame.columns:
        raise RuleSkip(RuleExecutionStatus.SKIPPED_DEPENDENCY, "缺少目标列")
    target = pd.to_numeric(frame[target_name], errors="coerce")
    profile = context.profiles.profiles[role]
    thresholds = context.config.thresholds
    findings: list[Finding] = []
    for column, item in profile.column_profiles.items():
        if column == target_name or column in context.config.column_roles.ignored:
            continue
        if item.inferred_type not in NUMERIC_TYPES:
            continue
        feature = pd.to_numeric(frame[column], errors="coerce")
        pairs = pd.concat([feature, target], axis=1).dropna()
        if len(pairs) < 30:
            continue
        rho = float(pairs.iloc[:, 0].corr(pairs.iloc[:, 1], method="spearman"))
        if not math.isfinite(rho):
            continue
        absolute = abs(rho)
        severity = None
        threshold = None
        if absolute >= thresholds.extreme_target_correlation_high:
            severity, threshold = Severity.HIGH, thresholds.extreme_target_correlation_high
        elif absolute >= thresholds.extreme_target_correlation_medium:
            severity, threshold = Severity.MEDIUM, thresholds.extreme_target_correlation_medium
        if severity is not None:
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[role],
                    columns=[column, target_name],
                    severity=severity,
                    summary=f"特征 {column!r} 与回归目标的 Spearman |rho|={absolute:.4f}。",
                    impact="极强关系可能是真实结构，也可能来自目标派生或后验字段。",
                    recommendation="核对字段生成时间和计算公式，并做时间外验证。",
                    limitation="相关性不能单独证明泄漏或因果。",
                    metric_name="absolute_spearman_rho",
                    metric_value=absolute,
                    threshold=threshold,
                    requires_user_confirmation=True,
                )
            )
    return findings


def leakage_name_hint(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    role = DatasetRole.PRIMARY if DatasetRole.PRIMARY in context.datasets else DatasetRole.TRAIN
    frame = context.datasets[role].frame
    target = context.config.column_roles.target.casefold()
    tokens = (
        "target",
        "label",
        "outcome",
        "final",
        "result",
        "after",
        "approved",
        "目标",
        "标签",
        "结果",
        "最终",
        "审批后",
    )
    findings: list[Finding] = []
    for column in frame.columns:
        name = str(column)
        normalized = name.casefold()
        if normalized == target or name in context.config.column_roles.ignored:
            continue
        hinted = any(token in normalized for token in tokens) or (
            len(target) >= 3 and target in normalized
        )
        if hinted:
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[role],
                    columns=[name],
                    summary=f"特征名 {name!r} 命中目标或后验语义提示。",
                    impact="该字段可能在预测时不可用，需要审查生成时点。",
                    recommendation="核对数据字典和可用时间；不要仅凭名称自动删除。",
                    limitation="名称匹配只作为低置信度审查提示，不单独导致 FAIL。",
                    metric_name="name_hint",
                    metric_value=True,
                    requires_user_confirmation=True,
                )
            )
    return findings


def no_stable_id(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    if context.config.column_roles.ids:
        return []
    role = DatasetRole.PRIMARY if DatasetRole.PRIMARY in context.datasets else DatasetRole.TRAIN
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[role],
            summary="项目未配置稳定记录 ID。",
            impact="数据版本变化后，行号证据可能无法稳定对应同一记录。",
            recommendation="为复检和审计配置稳定记录键，但不要把它作为模型特征。",
            metric_name="stable_id_configured",
            metric_value=False,
        )
    ]


def split_strategy_unknown(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    if context.config.split.strategy is not SplitStrategy.UNKNOWN:
        return []
    return [
        make_finding(
            context,
            definition,
            dataset_roles=[DatasetRole.TRAIN, DatasetRole.TEST],
            summary="train/test 划分策略未说明。",
            impact="无法判断实体、组或时间依赖是否被正确隔离。",
            recommendation="明确 random、stratified、group 或 time，并记录理由。",
            metric_name="split_strategy",
            metric_value="unknown",
        )
    ]


def random_seed_not_recorded(context: RuleContext, definition: RuleDefinition) -> list[Finding]:
    return []


def missingness_associated_with_target(
    context: RuleContext, definition: RuleDefinition
) -> list[Finding]:
    role = DatasetRole.PRIMARY if DatasetRole.PRIMARY in context.datasets else DatasetRole.TRAIN
    frame = context.datasets[role].frame
    target_name = context.config.column_roles.target
    if target_name not in frame.columns:
        raise RuleSkip(RuleExecutionStatus.SKIPPED_DEPENDENCY, "缺少目标列")
    target = frame[target_name]
    findings: list[Finding] = []
    for column in _common_target_features(context, frame):
        missing = frame[column].isna()
        missing_ratio = float(missing.mean()) if len(frame) else 0.0
        if missing_ratio < 0.05 or missing_ratio > 0.95:
            continue
        valid = target.notna()
        missing_group = target[valid & missing]
        present_group = target[valid & ~missing]
        if min(len(missing_group), len(present_group)) < 10:
            continue
        if context.config.task_type is TaskType.CLASSIFICATION:
            categories = list(set(missing_group.tolist()).union(present_group.tolist()))
            left = missing_group.value_counts(normalize=True).reindex(categories, fill_value=0)
            right = present_group.value_counts(normalize=True).reindex(categories, fill_value=0)
            effect = float(0.5 * np.abs(left.to_numpy() - right.to_numpy()).sum())
        else:
            left = pd.to_numeric(missing_group, errors="coerce").dropna()
            right = pd.to_numeric(present_group, errors="coerce").dropna()
            combined = pd.concat([left, right])
            scale = float(combined.quantile(0.75) - combined.quantile(0.25))
            if not scale:
                continue
            effect = abs(float(left.median() - right.median())) / scale
        if effect >= 0.1:
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[role],
                    columns=[column, target_name],
                    summary=f"特征 {column!r} 的缺失指示与目标效果量为 {effect:.3f}。",
                    impact="缺失可能携带预测信息，也可能反映采集偏差。",
                    recommendation="审查缺失机制，并在训练折内评估缺失指示和填补策略。",
                    limitation="效果量提示不证明因果，也不直接建议删除或填补。",
                    metric_name="missingness_target_effect",
                    metric_value=effect,
                    threshold=0.1,
                    requires_user_confirmation=True,
                )
            )
    return findings


def _common_target_features(context: RuleContext, frame: pd.DataFrame) -> list[str]:
    excluded = {
        context.config.column_roles.target,
        *context.config.column_roles.ignored,
        *context.config.column_roles.ids,
    }
    return [str(column) for column in frame.columns if str(column) not in excluded]


def highly_correlated_feature_pair(
    context: RuleContext, definition: RuleDefinition
) -> list[Finding]:
    role = DatasetRole.PRIMARY if DatasetRole.PRIMARY in context.datasets else DatasetRole.TRAIN
    frame = context.datasets[role].frame
    profile = context.profiles.profiles[role]
    candidates = [
        column
        for column in _common_target_features(context, frame)
        if profile.column_profiles[column].inferred_type in NUMERIC_TYPES
    ]
    limit = context.config.limits.max_numeric_columns_for_pairwise
    if len(candidates) > limit:

        def candidate_order(column: str) -> tuple[float, float, str]:
            item = profile.column_profiles[column]
            standard_deviation = (
                item.numeric.standard_deviation
                if item.numeric is not None and item.numeric.standard_deviation is not None
                else 0.0
            )
            return (item.missing_ratio, -standard_deviation, column)

        candidates = sorted(candidates, key=candidate_order)[:limit]
    threshold = context.config.thresholds.feature_pair_correlation_medium
    findings: list[Finding] = []
    for left_name, right_name in combinations(candidates, 2):
        left = pd.to_numeric(frame[left_name], errors="coerce")
        right = pd.to_numeric(frame[right_name], errors="coerce")
        pairs = pd.concat([left, right], axis=1).dropna()
        if len(pairs) < 100:
            continue
        rho = float(pairs.iloc[:, 0].corr(pairs.iloc[:, 1], method="spearman"))
        if math.isfinite(rho) and abs(rho) >= threshold:
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[role],
                    columns=[left_name, right_name],
                    summary=(
                        f"特征 {left_name!r} 与 {right_name!r} 的 Spearman |rho|={abs(rho):.4f}。"
                    ),
                    impact="高度相关可能表示重复测量或派生关系，并增加不稳定性。",
                    recommendation="检查字段来源和验证稳定性，不要仅凭相关性自动删除。",
                    limitation="相关不代表因果；候选列数量受资源限制。",
                    metric_name="absolute_spearman_rho",
                    metric_value=abs(rho),
                    threshold=threshold,
                    requires_user_confirmation=True,
                )
            )
    return findings


def statistical_outlier_candidate(
    context: RuleContext, definition: RuleDefinition
) -> list[Finding]:
    findings: list[Finding] = []
    multiplier = context.config.thresholds.outlier_iqr_multiplier
    for role, frame_loaded in context.datasets.items():
        frame = frame_loaded.frame
        profile = context.profiles.profiles[role]
        candidates: list[tuple[float, str, int, pd.Series]] = []
        for column in _common_target_features(context, frame):
            if profile.column_profiles[column].inferred_type not in NUMERIC_TYPES:
                continue
            numeric = pd.to_numeric(frame[column], errors="coerce")
            finite = numeric.replace([np.inf, -np.inf], np.nan).dropna()
            if len(finite) < 20:
                continue
            q1, q3 = float(finite.quantile(0.25)), float(finite.quantile(0.75))
            spread = q3 - q1
            if spread <= 0:
                continue
            mask = numeric.lt(q1 - multiplier * spread) | numeric.gt(q3 + multiplier * spread)
            count = int(mask.sum())
            if count:
                candidates.append((ratio(count, len(finite)), column, count, mask))
        for affected_ratio, column, count, mask in sorted(candidates, reverse=True)[:10]:
            findings.append(
                make_finding(
                    context,
                    definition,
                    dataset_roles=[role],
                    columns=[column],
                    summary=(
                        f"数值列 {column!r} 有 {count} 个极端 IQR 候选，占 {affected_ratio:.2%}。"
                    ),
                    impact="极端值可能是真实长尾、采集异常或计算错误。",
                    recommendation="结合显式业务范围和采集过程确认；不要自动删除或截尾。",
                    limitation="统计异常不是业务范围违规。",
                    metric_name="outlier_candidate_ratio",
                    metric_value=affected_ratio,
                    threshold=f"IQR x {multiplier:g}",
                    affected_rows=count,
                    affected_ratio=min(affected_ratio, 1.0),
                    evidence=row_references(
                        context,
                        role,
                        frame,
                        frame.index[mask.fillna(False)],
                        column=column,
                    ),
                )
            )
    return findings


ADVANCED_EVALUATORS = {
    "DR-MS-004": missingness_associated_with_target,
    "DR-SC-001": train_test_schema_missing,
    "DR-SC-002": train_test_extra_column,
    "DR-SC-003": train_test_type_mismatch,
    "DR-SC-004": train_test_full_row_overlap,
    "DR-SC-005": train_test_id_overlap,
    "DR-SC-006": train_test_group_overlap,
    "DR-SC-007": time_split_order_violation,
    "DR-SC-008": unseen_test_categories,
    "DR-SC-009": missingness_drift,
    "DR-SC-010": numeric_distribution_drift,
    "DR-SC-011": categorical_distribution_drift,
    "DR-LK-001": feature_equals_target,
    "DR-LK-002": deterministic_target_mapping,
    "DR-LK-003": extreme_target_correlation,
    "DR-LK-004": leakage_name_hint,
    "DR-RP-001": no_stable_id,
    "DR-RP-002": split_strategy_unknown,
    "DR-RP-003": random_seed_not_recorded,
    "DR-FT-001": highly_correlated_feature_pair,
    "DR-FT-002": statistical_outlier_candidate,
}
