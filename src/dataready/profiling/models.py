"""Value-safe dataset and column profile models."""

from __future__ import annotations

from pydantic import Field

from dataready.models import Confidence, DatasetRole, SemanticType, StrictModel


class MaskedValueCount(StrictModel):
    masked_value: str
    count: int = Field(ge=1)
    ratio: float = Field(ge=0, le=1)


class NumericSummary(StrictModel):
    minimum: float | None = None
    maximum: float | None = None
    mean: float | None = None
    standard_deviation: float | None = None
    median: float | None = None
    quantiles: dict[str, float] = Field(default_factory=dict)


class StringSummary(StrictModel):
    min_length: int | None = Field(default=None, ge=0)
    max_length: int | None = Field(default=None, ge=0)
    mean_length: float | None = Field(default=None, ge=0)


class ColumnProfile(StrictModel):
    name: str
    position: int = Field(ge=0)
    raw_dtype: str
    inferred_type: SemanticType
    type_confidence: Confidence
    reasons: list[str] = Field(default_factory=list)
    non_null_count: int = Field(ge=0)
    missing_count: int = Field(ge=0)
    missing_ratio: float = Field(ge=0, le=1)
    unique_count: int = Field(ge=0)
    unique_ratio: float = Field(ge=0, le=1)
    top_values_masked: list[MaskedValueCount] = Field(default_factory=list)
    numeric: NumericSummary | None = None
    strings: StringSummary | None = None
    parse_rates: dict[str, float] = Field(default_factory=dict)
    has_infinite: bool = False
    infinite_count: int = Field(default=0, ge=0)
    has_empty_string: bool = False
    empty_string_count: int = Field(default=0, ge=0)
    sample_hashes: list[str] = Field(default_factory=list)
    sensitive_kind: str | None = None
    warnings: list[str] = Field(default_factory=list)


class DatasetProfile(StrictModel):
    dataset_role: DatasetRole
    rows: int = Field(ge=0)
    columns: int = Field(ge=0)
    file_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    target_column: str | None = None
    missing_cells: int = Field(ge=0)
    duplicate_rows: int = Field(ge=0)
    semantic_type_counts: dict[SemanticType, int]
    column_profiles: dict[str, ColumnProfile]
    statistics_sampled: bool = False
    statistics_sample_rows: int = Field(ge=0)
    warnings: list[str] = Field(default_factory=list)


class ProfileBundle(StrictModel):
    profiles: dict[DatasetRole, DatasetProfile]
    limitations: list[str] = Field(default_factory=list)
