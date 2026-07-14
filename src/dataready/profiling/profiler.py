"""Deterministic, value-safe dataset and column profiling."""

from __future__ import annotations

from collections import Counter
from typing import Any

import numpy as np
import pandas as pd

from dataready.errors import DataReadyError, ErrorCode
from dataready.ingestion import LoadedDataset
from dataready.models import DatasetRole, ProjectConfig, SemanticType
from dataready.profiling.models import (
    ColumnProfile,
    DatasetProfile,
    MaskedValueCount,
    NumericSummary,
    ProfileBundle,
    StringSummary,
)
from dataready.profiling.sampling import StableSampler
from dataready.profiling.semantic_types import TypeInference, infer_semantic_type
from dataready.security import detect_sensitive_kind, mask_value, safe_value_hash


def _finite_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) else None


def _numeric_summary(series: pd.Series) -> tuple[NumericSummary | None, int]:
    numeric = pd.to_numeric(series, errors="coerce")
    array = numeric.to_numpy(dtype=float, na_value=np.nan)
    infinite_count = int(np.isinf(array).sum())
    finite = pd.Series(array[np.isfinite(array)], dtype="float64")
    if finite.empty:
        return None, infinite_count
    quantile_values = finite.quantile([0.01, 0.25, 0.50, 0.75, 0.99]).tolist()
    return (
        NumericSummary(
            minimum=_finite_float(finite.min()),
            maximum=_finite_float(finite.max()),
            mean=_finite_float(finite.mean()),
            standard_deviation=_finite_float(finite.std(ddof=1)),
            median=_finite_float(finite.median()),
            quantiles=dict(
                zip(
                    ("p01", "p25", "p50", "p75", "p99"),
                    (float(value) for value in quantile_values),
                    strict=True,
                )
            ),
        ),
        infinite_count,
    )


def _string_summary(series: pd.Series) -> StringSummary | None:
    strings = series.dropna().astype("string")
    if strings.empty:
        return None
    lengths = strings.str.len()
    return StringSummary(
        min_length=int(lengths.min()),
        max_length=int(lengths.max()),
        mean_length=float(lengths.mean()),
    )


def _masked_top_values(
    series: pd.Series,
    *,
    sensitive_kind: str | None,
    config: ProjectConfig,
) -> list[MaskedValueCount]:
    non_null = series.dropna()
    if non_null.empty or config.evidence_mode.value == "none":
        return []
    counts = non_null.value_counts(dropna=True).head(config.limits.max_categories_in_report)
    denominator = len(non_null)
    result: list[MaskedValueCount] = []
    for value, count in counts.items():
        masked = mask_value(
            value,
            mode=config.evidence_mode,
            sensitive_kind=sensitive_kind,
        )
        if masked is not None:
            result.append(
                MaskedValueCount(
                    masked_value=masked,
                    count=int(count),
                    ratio=float(count / denominator),
                )
            )
    return result


def _profile_column(
    full_series: pd.Series,
    stat_series: pd.Series,
    *,
    column_name: str,
    position: int,
    config: ProjectConfig,
) -> ColumnProfile:
    inference: TypeInference = infer_semantic_type(
        stat_series,
        column_name=column_name,
        roles=config.column_roles,
        thresholds=config.thresholds,
    )
    rows = len(full_series)
    missing_count = int(full_series.isna().sum())
    non_null_count = rows - missing_count
    unique_count = int(full_series.nunique(dropna=True))
    unique_ratio = float(unique_count / non_null_count) if non_null_count else 0.0
    strings = full_series.dropna().astype("string")
    empty_string_count = (
        int(strings.str.fullmatch(r"\s*", na=False).sum()) if not strings.empty else 0
    )
    sample_strings = strings.head(20).tolist()
    sensitive_kind = detect_sensitive_kind(column_name, sample_strings)
    numeric = None
    infinite_count = 0
    if sensitive_kind is None and inference.semantic_type in {
        SemanticType.INTEGER,
        SemanticType.FLOAT,
        SemanticType.NUMERIC_TEXT,
    }:
        numeric, infinite_count = _numeric_summary(stat_series)
    warnings: list[str] = []
    if inference.datetime_ambiguous:
        warnings.append("日期格式存在日/月歧义，需用户确认。")
    sample_hashes = [
        safe_value_hash(value, context=f"profile:{column_name}")[:16]
        for value in full_series.dropna().head(5).tolist()
    ]
    return ColumnProfile(
        name=column_name,
        position=position,
        raw_dtype=str(full_series.dtype),
        inferred_type=inference.semantic_type,
        type_confidence=inference.confidence,
        reasons=inference.reasons,
        non_null_count=non_null_count,
        missing_count=missing_count,
        missing_ratio=float(missing_count / rows) if rows else 0.0,
        unique_count=unique_count,
        unique_ratio=unique_ratio,
        top_values_masked=_masked_top_values(
            full_series,
            sensitive_kind=sensitive_kind,
            config=config,
        ),
        numeric=numeric,
        strings=_string_summary(stat_series),
        parse_rates=inference.parse_rates,
        has_infinite=infinite_count > 0,
        infinite_count=infinite_count,
        has_empty_string=empty_string_count > 0,
        empty_string_count=empty_string_count,
        sample_hashes=sample_hashes,
        sensitive_kind=sensitive_kind,
        warnings=warnings,
    )


class DatasetProfiler:
    """Build profiles using full structural metrics and stable statistical samples."""

    def build(
        self,
        datasets: dict[DatasetRole, LoadedDataset],
        config: ProjectConfig,
    ) -> ProfileBundle:
        sampler = StableSampler(config.random_seed)
        profiles: dict[DatasetRole, DatasetProfile] = {}
        limitations: list[str] = []
        for role, loaded in datasets.items():
            frame = loaded.frame
            sampled = len(frame) > config.limits.max_stat_rows
            stat_frame = (
                sampler.sample(
                    frame,
                    count=config.limits.max_stat_rows,
                    file_hash=loaded.preflight.sha256,
                    id_columns=config.column_roles.ids,
                )
                if sampled
                else frame
            )
            if sampled:
                limitations.append(
                    f"{role.value} 的高成本统计使用稳定抽样 "
                    f"{len(stat_frame)}/{len(frame)} 行；结构规则仍使用全量。"
                )
            try:
                column_profiles = {
                    str(column): _profile_column(
                        frame[column],
                        stat_frame[column],
                        column_name=str(column),
                        position=position,
                        config=config,
                    )
                    for position, column in enumerate(frame.columns)
                }
                type_counts = Counter(profile.inferred_type for profile in column_profiles.values())
                profiles[role] = DatasetProfile(
                    dataset_role=role,
                    rows=len(frame),
                    columns=len(frame.columns),
                    file_hash=loaded.preflight.sha256,
                    target_column=(
                        config.column_roles.target
                        if config.column_roles.target in frame.columns
                        else None
                    ),
                    missing_cells=int(frame.isna().sum().sum()),
                    duplicate_rows=int(frame.duplicated(keep="first").sum()),
                    semantic_type_counts={
                        semantic_type: type_counts.get(semantic_type, 0)
                        for semantic_type in SemanticType
                    },
                    column_profiles=column_profiles,
                    statistics_sampled=sampled,
                    statistics_sample_rows=len(stat_frame),
                    warnings=list(loaded.preflight.warnings),
                )
            except DataReadyError:
                raise
            except (TypeError, ValueError, OverflowError, MemoryError) as exc:
                raise DataReadyError(
                    ErrorCode.PROFILE_FAILED,
                    "数据画像失败。",
                    "请检查列类型和资源限制，并使用脱敏最小样例复现。",
                    context={"dataset_role": role.value},
                    cause_type=type(exc).__name__,
                ) from exc
        return ProfileBundle(profiles=profiles, limitations=limitations)
