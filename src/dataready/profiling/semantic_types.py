"""Conservative semantic type inference with recorded reasons."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from pandas.api import types as pdt

from dataready.models import ColumnRoles, Confidence, SemanticType, ThresholdConfig

DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y-%m-%d %H:%M:%S",
    "%Y/%m/%d %H:%M:%S",
    "%d/%m/%Y",
    "%m/%d/%Y",
)


@dataclass(frozen=True, slots=True)
class TypeInference:
    semantic_type: SemanticType
    confidence: Confidence
    reasons: list[str]
    parse_rates: dict[str, float]
    datetime_ambiguous: bool = False


def _parse_rate(parsed: pd.Series, denominator: int) -> float:
    return float(parsed.notna().sum() / denominator) if denominator else 0.0


def _datetime_rates(strings: pd.Series) -> tuple[float, bool, str | None]:
    rates: list[tuple[str, float]] = []
    for date_format in DATE_FORMATS:
        parsed = pd.to_datetime(strings, format=date_format, errors="coerce")
        rates.append((date_format, _parse_rate(parsed, len(strings))))
    rates.sort(key=lambda item: item[1], reverse=True)
    best_format, best_rate = rates[0] if rates else (None, 0.0)
    slash_day_month = {item[0]: item[1] for item in rates}
    ambiguous = (
        slash_day_month.get("%d/%m/%Y", 0.0) >= 0.95
        and slash_day_month.get("%m/%d/%Y", 0.0) >= 0.95
    )
    return best_rate, ambiguous, best_format


def infer_semantic_type(
    series: pd.Series,
    *,
    column_name: str,
    roles: ColumnRoles,
    thresholds: ThresholdConfig,
) -> TypeInference:
    """Infer a semantic type without converting the source series."""

    if column_name in roles.categorical_overrides:
        return TypeInference(
            SemanticType.CATEGORICAL,
            Confidence.HIGH,
            ["用户配置 categorical override"],
            {},
        )
    if column_name in roles.numeric_overrides:
        return TypeInference(
            SemanticType.FLOAT,
            Confidence.HIGH,
            ["用户配置 numeric override"],
            {},
        )
    if column_name in roles.datetime_overrides or column_name == roles.time:
        return TypeInference(
            SemanticType.DATETIME,
            Confidence.HIGH,
            ["用户配置 datetime/time 角色"],
            {},
        )

    non_null = series.dropna()
    if non_null.empty:
        return TypeInference(SemanticType.NULL, Confidence.HIGH, ["所有值均为空"], {})
    if pdt.is_bool_dtype(series.dtype):
        return TypeInference(SemanticType.BOOLEAN, Confidence.HIGH, ["原生布尔 dtype"], {})
    if pdt.is_integer_dtype(series.dtype):
        return TypeInference(SemanticType.INTEGER, Confidence.HIGH, ["原生整数 dtype"], {})
    if pdt.is_float_dtype(series.dtype):
        return TypeInference(SemanticType.FLOAT, Confidence.HIGH, ["原生浮点 dtype"], {})
    if pdt.is_datetime64_any_dtype(series.dtype):
        return TypeInference(SemanticType.DATETIME, Confidence.HIGH, ["原生日期 dtype"], {})

    strings = non_null.astype("string")
    stripped = strings.str.strip()
    numeric = pd.to_numeric(stripped, errors="coerce")
    numeric_rate = _parse_rate(numeric, len(strings))
    datetime_rate, ambiguous, best_format = _datetime_rates(stripped)
    parse_rates = {"numeric": numeric_rate, "datetime": datetime_rate}
    unique_ratio = float(non_null.nunique(dropna=True) / len(non_null))
    lengths = strings.str.len()
    mean_length = float(lengths.mean()) if not lengths.empty else 0.0

    if numeric_rate >= thresholds.numeric_parse_ratio:
        return TypeInference(
            SemanticType.NUMERIC_TEXT,
            Confidence.HIGH,
            [f"数值安全解析率 {numeric_rate:.3f}"],
            parse_rates,
        )
    if datetime_rate >= thresholds.datetime_parse_ratio:
        confidence = Confidence.LOW if ambiguous else Confidence.MEDIUM
        reasons = [f"单一日期格式 {best_format} 解析率 {datetime_rate:.3f}"]
        if ambiguous:
            reasons.append("日期格式存在日/月歧义")
        return TypeInference(
            SemanticType.DATETIME_TEXT,
            confidence,
            reasons,
            parse_rates,
            ambiguous,
        )
    name_lower = column_name.casefold()
    id_hint = any(token in name_lower for token in ("id", "编号", "编码", "key", "uuid"))
    if unique_ratio >= thresholds.identifier_unique_ratio and (id_hint or mean_length <= 64):
        return TypeInference(
            SemanticType.IDENTIFIER,
            Confidence.MEDIUM,
            [f"唯一率 {unique_ratio:.3f}，具有标识符候选特征"],
            parse_rates,
        )
    if mean_length >= 80 or (unique_ratio >= 0.8 and mean_length >= 30):
        return TypeInference(
            SemanticType.FREE_TEXT,
            Confidence.MEDIUM,
            [f"平均文本长度 {mean_length:.1f}，唯一率 {unique_ratio:.3f}"],
            parse_rates,
        )
    return TypeInference(
        SemanticType.CATEGORICAL,
        Confidence.MEDIUM,
        [f"字符串/对象列，唯一率 {unique_ratio:.3f}"],
        parse_rates,
    )
