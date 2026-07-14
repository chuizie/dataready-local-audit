"""Versioned Pydantic v2 domain and configuration contracts."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time
from enum import StrEnum
from pathlib import Path
from typing import Any, Self
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

from dataready.errors import StructuredError

RULE_ID_PATTERN = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+){2,}$")
CUSTOM_RULE_ID_PATTERN = re.compile(r"^CU_[A-Z0-9_]{1,61}$")
PROJECT_SLUG_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
UNSAFE_REGEX_PATTERN = re.compile(r"\([^)]*[+*][^)]*\)[+*{]|\\[1-9]|\(\?")


class StrictModel(BaseModel):
    """Shared strict, immutable Pydantic configuration."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )


class TaskType(StrEnum):
    CLASSIFICATION = "classification"
    REGRESSION = "regression"


class DatasetMode(StrEnum):
    SINGLE = "single"
    TRAIN_TEST = "train_test"


class DatasetRole(StrEnum):
    PRIMARY = "primary"
    TRAIN = "train"
    TEST = "test"


class DatasetFormat(StrEnum):
    CSV = "csv"
    XLSX = "xlsx"


class SplitStrategy(StrEnum):
    UNKNOWN = "unknown"
    RANDOM = "random"
    STRATIFIED = "stratified"
    GROUP = "group"
    TIME = "time"


class ScanMode(StrEnum):
    QUICK = "quick"
    STANDARD = "standard"
    DEEP = "deep"


class Severity(StrEnum):
    BLOCKER = "blocker"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Readiness(StrEnum):
    FAIL = "fail"
    CONDITIONAL_PASS = "conditional_pass"
    PASS = "pass"


class FindingStatus(StrEnum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"
    SUPPRESSED = "suppressed"


class EvidenceMode(StrEnum):
    NONE = "none"
    MASKED = "masked"
    RAW_LOCAL = "raw_local"


class AutoFixCapability(StrEnum):
    NONE = "none"
    SUGGESTION_ONLY = "suggestion_only"
    SAFE_PREVIEW = "safe_preview"


class RunStatus(StrEnum):
    CREATED = "created"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"


class RuleExecutionStatus(StrEnum):
    EXECUTED = "executed"
    SKIPPED_NOT_APPLICABLE = "skipped_not_applicable"
    SKIPPED_DISABLED = "skipped_disabled"
    SKIPPED_DEPENDENCY = "skipped_dependency"
    FAILED = "failed"


class RuleCost(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class SemanticType(StrEnum):
    NULL = "null"
    BOOLEAN = "boolean"
    INTEGER = "integer"
    FLOAT = "float"
    NUMERIC_TEXT = "numeric_text"
    DATETIME = "datetime"
    DATETIME_TEXT = "datetime_text"
    CATEGORICAL = "categorical"
    FREE_TEXT = "free_text"
    IDENTIFIER = "identifier"
    UNKNOWN = "unknown"


class EvidenceType(StrEnum):
    ROW_REFERENCE = "row_reference"
    AGGREGATE = "aggregate"
    COLUMN_PAIR = "column_pair"
    CATEGORY = "category"
    SCHEMA_DIFF = "schema_diff"
    TIME_RANGE = "time_range"
    MASKED_SAMPLE = "masked_sample"


class CustomRuleType(StrEnum):
    REQUIRED_COLUMN = "required_column"
    NOT_NULL = "not_null"
    UNIQUE = "unique"
    NUMERIC_RANGE = "numeric_range"
    ALLOWED_VALUES = "allowed_values"
    REGEX = "regex"
    DATETIME_RANGE = "datetime_range"


class ComparisonStatus(StrEnum):
    RESOLVED = "resolved"
    UNCHANGED = "unchanged"
    NEW = "new"
    CHANGED = "changed"
    SUPPRESSED = "suppressed"


class DatasetSpec(StrictModel):
    """Description of one supported local tabular input."""

    role: DatasetRole
    path: Path
    format: DatasetFormat
    sheet_name: str | None = None
    encoding: str | None = None
    delimiter: str | None = None
    header_row: int = Field(default=0, ge=0)
    na_values: list[str] = Field(default_factory=list)
    decimal: str = Field(default=".", min_length=1, max_length=1)
    thousands: str | None = Field(default=None, min_length=1, max_length=1)
    timezone: str | None = None

    @field_validator("path", mode="before")
    @classmethod
    def reject_remote_path(cls, value: Any) -> Any:
        text = str(value).strip()
        if "://" in text or text.lower().startswith(("file:", "data:")):
            raise ValueError("只允许本地文件路径，不允许 URL 或 URI")
        return value

    @field_validator("delimiter")
    @classmethod
    def validate_delimiter(cls, value: str | None) -> str | None:
        if value is not None and value not in {",", "\t", ";", "|"}:
            raise ValueError("delimiter 只能是逗号、制表符、分号或竖线")
        return value

    @model_validator(mode="after")
    def validate_format_options(self) -> Self:
        if self.format is DatasetFormat.XLSX and not self.sheet_name:
            raise ValueError("XLSX 数据集必须显式设置 sheet_name")
        if self.format is DatasetFormat.XLSX and (self.encoding or self.delimiter):
            raise ValueError("XLSX 数据集不能设置 encoding 或 delimiter")
        if self.format is DatasetFormat.CSV and self.sheet_name is not None:
            raise ValueError("CSV 数据集不能设置 sheet_name")
        if self.thousands is not None and self.thousands == self.decimal:
            raise ValueError("decimal 和 thousands 不能相同")
        return self


class DatasetCollection(StrictModel):
    primary: DatasetSpec | None = None
    train: DatasetSpec | None = None
    test: DatasetSpec | None = None


class ColumnRoles(StrictModel):
    target: str = Field(min_length=1)
    ids: list[str] = Field(default_factory=list)
    groups: list[str] = Field(default_factory=list)
    time: str | None = None
    ignored: list[str] = Field(default_factory=list)
    categorical_overrides: list[str] = Field(default_factory=list)
    numeric_overrides: list[str] = Field(default_factory=list)
    datetime_overrides: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def roles_must_be_unambiguous(self) -> Self:
        named_roles = {
            "target": [self.target],
            "ids": self.ids,
            "groups": self.groups,
            "time": [self.time] if self.time else [],
            "ignored": self.ignored,
        }
        seen: dict[str, str] = {}
        for role_name, columns in named_roles.items():
            if len(columns) != len(set(columns)):
                raise ValueError(f"column_roles.{role_name} 包含重复列名")
            for column in columns:
                previous = seen.get(column)
                if previous is not None:
                    raise ValueError(f"列 {column!r} 同时属于 {previous} 和 {role_name}")
                seen[column] = role_name

        override_groups = {
            "categorical_overrides": self.categorical_overrides,
            "numeric_overrides": self.numeric_overrides,
            "datetime_overrides": self.datetime_overrides,
        }
        override_seen: dict[str, str] = {}
        for role_name, columns in override_groups.items():
            if len(columns) != len(set(columns)):
                raise ValueError(f"column_roles.{role_name} 包含重复列名")
            for column in columns:
                previous = override_seen.get(column)
                if previous is not None:
                    raise ValueError(f"列 {column!r} 同时出现在 {previous} 和 {role_name}")
                override_seen[column] = role_name
        return self


class SplitConfig(StrictModel):
    strategy: SplitStrategy = SplitStrategy.UNKNOWN
    expected_entity_disjoint: bool = False
    expected_group_disjoint: bool = False
    train_before_test: bool = False
    allow_equal_time_boundary: bool = False


class LimitConfig(StrictModel):
    """All resource and evidence limits used by the local runtime."""

    max_file_mib: int = Field(default=50, ge=1, le=2048)
    max_rows: int = Field(default=500_000, ge=1)
    max_columns: int = Field(default=100, ge=1)
    max_plot_rows: int = Field(default=20_000, ge=1)
    max_stat_rows: int = Field(default=100_000, ge=1)
    max_evidence_rows_per_finding: int = Field(default=5, ge=0, le=100)
    max_categories_in_report: int = Field(default=30, ge=1, le=10_000)
    max_numeric_columns_for_pairwise: int = Field(default=50, ge=2, le=500)
    max_xlsx_entries: int = Field(default=10_000, ge=1)
    max_xlsx_uncompressed_mib: int = Field(default=500, ge=1, le=4096)
    max_xlsx_compression_ratio: float = Field(default=100.0, ge=1.0, le=10_000.0)
    max_xlsx_sheets: int = Field(default=100, ge=1, le=10_000)
    max_regex_length: int = Field(default=500, ge=1, le=10_000)
    max_allowed_values: int = Field(default=10_000, ge=1, le=100_000)


class ThresholdConfig(StrictModel):
    """Central P0 thresholds from specification section 16."""

    min_rows_warning: int = Field(default=100, ge=1)
    target_missing_blocker_ratio: float = Field(default=0.20, ge=0, le=1)
    classification_max_classes: int = Field(default=100, ge=2)
    classification_max_class_ratio: float = Field(default=0.20, ge=0, le=1)
    class_imbalance_high_minority_ratio: float = Field(default=0.01, ge=0, le=1)
    class_imbalance_medium_minority_ratio: float = Field(default=0.05, ge=0, le=1)
    class_imbalance_high_count_ratio: float = Field(default=100, ge=1)
    class_imbalance_medium_count_ratio: float = Field(default=20, ge=1)
    duplicate_high_ratio: float = Field(default=0.05, ge=0, le=1)
    train_test_overlap_blocker_ratio: float = Field(default=0.005, ge=0, le=1)
    train_test_overlap_blocker_count: int = Field(default=50, ge=1)
    high_missing_high_ratio: float = Field(default=0.95, ge=0, le=1)
    high_missing_medium_ratio: float = Field(default=0.60, ge=0, le=1)
    high_missing_low_ratio: float = Field(default=0.20, ge=0, le=1)
    missingness_drift_high_delta: float = Field(default=0.20, ge=0, le=1)
    missingness_drift_medium_delta: float = Field(default=0.10, ge=0, le=1)
    near_constant_medium_ratio: float = Field(default=0.995, ge=0, le=1)
    near_constant_low_ratio: float = Field(default=0.98, ge=0, le=1)
    identifier_unique_ratio: float = Field(default=0.98, ge=0, le=1)
    high_cardinality_unique_ratio: float = Field(default=0.50, ge=0, le=1)
    high_cardinality_min_unique: int = Field(default=50, ge=2)
    numeric_parse_ratio: float = Field(default=0.95, ge=0, le=1)
    target_numeric_parse_ratio: float = Field(default=0.98, ge=0, le=1)
    datetime_parse_ratio: float = Field(default=0.95, ge=0, le=1)
    whitespace_ratio: float = Field(default=0.005, ge=0, le=1)
    unseen_category_high_ratio: float = Field(default=0.05, ge=0, le=1)
    psi_high: float = Field(default=0.25, ge=0)
    psi_medium: float = Field(default=0.10, ge=0)
    js_high: float = Field(default=0.30, ge=0, le=1)
    js_medium: float = Field(default=0.15, ge=0, le=1)
    extreme_target_correlation_high: float = Field(default=0.999, ge=0, le=1)
    extreme_target_correlation_medium: float = Field(default=0.98, ge=0, le=1)
    feature_pair_correlation_medium: float = Field(default=0.98, ge=0, le=1)
    deterministic_mapping_conditional_entropy_ratio: float = Field(default=0.01, ge=0, le=1)
    deterministic_mapping_coverage: float = Field(default=0.95, ge=0, le=1)
    deterministic_mapping_min_rows: int = Field(default=30, ge=1)
    mixed_type_minority_ratio: float = Field(default=0.01, ge=0, le=1)
    target_extreme_skew: float = Field(default=5.0, ge=0)
    outlier_iqr_multiplier: float = Field(default=3.0, gt=0)
    high_dimension_high_ratio: float = Field(default=0.5, ge=0)
    high_dimension_medium_ratio: float = Field(default=0.1, ge=0)

    @model_validator(mode="after")
    def validate_ordering(self) -> Self:
        ordered_groups = (
            (
                self.high_missing_low_ratio,
                self.high_missing_medium_ratio,
                self.high_missing_high_ratio,
            ),
            (
                self.class_imbalance_high_minority_ratio,
                self.class_imbalance_medium_minority_ratio,
            ),
            (self.psi_medium, self.psi_high),
            (self.js_medium, self.js_high),
            (
                self.extreme_target_correlation_medium,
                self.extreme_target_correlation_high,
            ),
        )
        if any(values != tuple(sorted(values)) for values in ordered_groups):
            raise ValueError("阈值的 medium/high 顺序无效")
        if self.near_constant_low_ratio > self.near_constant_medium_ratio:
            raise ValueError("near constant 阈值必须满足 low <= medium")
        return self


class SuppressionSpec(StrictModel):
    rule_id: str
    dataset_role: DatasetRole | None = None
    columns: list[str] = Field(default_factory=list)
    reason: str = Field(min_length=3, max_length=500)
    expires_at_utc: datetime | None = Field(
        default=None,
        validation_alias=AliasChoices("expires_at", "expires_at_utc"),
        serialization_alias="expires_at",
    )
    created_by: str | None = Field(default=None, max_length=200)

    @field_validator("rule_id")
    @classmethod
    def valid_rule_id(cls, value: str) -> str:
        if not RULE_ID_PATTERN.fullmatch(value):
            raise ValueError("suppression.rule_id 格式无效")
        return value

    @field_validator("expires_at_utc")
    @classmethod
    def require_expiry_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("suppression.expires_at 必须带时区")
        return value.astimezone(UTC) if value is not None else None


class CustomRuleSpec(StrictModel):
    """Validated declarative custom rule; no executable expressions are accepted."""

    id: str
    type: CustomRuleType
    column: str | None = None
    columns: list[str] = Field(default_factory=list)
    min: float | None = None
    max: float | None = None
    min_inclusive: bool = True
    max_inclusive: bool = True
    values: list[str | int | float | bool] = Field(default_factory=list)
    pattern: str | None = None
    start: datetime | date | None = None
    end: datetime | date | None = None
    allow_missing: bool = True
    severity: Severity = Severity.HIGH
    description: str = Field(default="用户定义的数据约束", min_length=1, max_length=1000)
    dataset_roles: list[DatasetRole] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def validate_custom_id(cls, value: str) -> str:
        if not CUSTOM_RULE_ID_PATTERN.fullmatch(value):
            raise ValueError("custom rule id 必须以 CU_ 开头并使用大写字母、数字或下划线")
        return value

    @field_validator("pattern")
    @classmethod
    def validate_safe_regex(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if len(value) > 500:
            raise ValueError("正则长度不能超过 500")
        if UNSAFE_REGEX_PATTERN.search(value):
            raise ValueError("正则包含不允许的高风险结构")
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError("正则语法无效") from exc
        return value

    @model_validator(mode="after")
    def validate_by_type(self) -> Self:
        if self.type is CustomRuleType.REQUIRED_COLUMN:
            if not self.column:
                raise ValueError("required_column 必须指定 column")
        elif self.type in {
            CustomRuleType.NOT_NULL,
            CustomRuleType.ALLOWED_VALUES,
            CustomRuleType.REGEX,
            CustomRuleType.NUMERIC_RANGE,
            CustomRuleType.DATETIME_RANGE,
        }:
            if not self.column:
                raise ValueError(f"{self.type.value} 必须指定 column")
        elif self.type is CustomRuleType.UNIQUE and not (self.columns or self.column):
            raise ValueError("unique 必须指定 column 或 columns")
        if self.type is CustomRuleType.NUMERIC_RANGE:
            if self.min is None and self.max is None:
                raise ValueError("numeric_range 至少指定 min/max 之一")
            if self.min is not None and self.max is not None and self.min > self.max:
                raise ValueError("numeric_range 必须满足 min <= max")
        if self.type is CustomRuleType.ALLOWED_VALUES and not self.values:
            raise ValueError("allowed_values 必须提供 values")
        if len(self.values) > 10_000:
            raise ValueError("allowed_values 不能超过 10,000 个")
        if self.type is CustomRuleType.REGEX and self.pattern is None:
            raise ValueError("regex 必须提供 pattern")
        if self.type is CustomRuleType.DATETIME_RANGE:
            if self.start is None and self.end is None:
                raise ValueError("datetime_range 至少指定 start/end 之一")
            if (
                self.start is not None
                and self.end is not None
                and _comparable_datetime(self.start) > _comparable_datetime(self.end)
            ):
                raise ValueError("datetime_range 必须满足 start <= end")
        return self


def _comparable_datetime(value: datetime | date) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is not None and value.utcoffset() is not None:
            return value.astimezone(UTC).replace(tzinfo=None)
        return value
    return datetime.combine(value, time.min)


class RuleConfig(StrictModel):
    enabled: list[str] = Field(default_factory=lambda: ["*"])
    disabled: list[str] = Field(default_factory=list)
    severity_overrides: dict[str, Severity] = Field(default_factory=dict)
    threshold_overrides: dict[str, dict[str, str | int | float | bool]] = Field(
        default_factory=dict
    )
    suppressions: list[SuppressionSpec] = Field(default_factory=list)
    custom_rules: list[CustomRuleSpec] = Field(default_factory=list)
    fail_fast: bool = False

    @model_validator(mode="after")
    def validate_selection(self) -> Self:
        if len(self.enabled) != len(set(self.enabled)):
            raise ValueError("rules.enabled 包含重复 rule_id")
        if len(self.disabled) != len(set(self.disabled)):
            raise ValueError("rules.disabled 包含重复 rule_id")
        if set(self.enabled).intersection(self.disabled):
            raise ValueError("同一 rule_id 不能同时启用和禁用")
        custom_ids = [rule.id for rule in self.custom_rules]
        if len(custom_ids) != len(set(custom_ids)):
            raise ValueError("custom rule id 在项目内必须唯一")
        threshold_fields = set(ThresholdConfig.model_fields)
        defaults = ThresholdConfig().model_dump(mode="python")
        for rule_id, overrides in self.threshold_overrides.items():
            if not RULE_ID_PATTERN.fullmatch(rule_id):
                raise ValueError(f"threshold override rule_id 格式无效: {rule_id}")
            unknown = set(overrides).difference(threshold_fields)
            if unknown:
                names = ", ".join(sorted(unknown))
                raise ValueError(f"未知阈值字段: {names}")
            ThresholdConfig.model_validate({**defaults, **overrides})
        return self


class ReportConfig(StrictModel):
    title: str | None = None
    include_column_profiles: bool = True
    include_charts: bool = True
    include_methodology: bool = True
    self_contained_html: bool = True


class ProjectConfig(StrictModel):
    """Top-level, versioned DataReady project configuration."""

    schema_version: str = Field(min_length=1)
    project_name: str = Field(min_length=1, max_length=200)
    project_slug: str | None = None
    task_type: TaskType
    dataset_mode: DatasetMode
    scan_mode: ScanMode = ScanMode.STANDARD
    locale: str = "zh_CN"
    random_seed: int = 42
    evidence_mode: EvidenceMode = EvidenceMode.MASKED
    output_dir: Path = Path("./output")
    service_mode: bool = False
    datasets: DatasetCollection
    column_roles: ColumnRoles
    split: SplitConfig = Field(default_factory=SplitConfig)
    limits: LimitConfig = Field(default_factory=LimitConfig)
    thresholds: ThresholdConfig = Field(default_factory=ThresholdConfig)
    rules: RuleConfig = Field(default_factory=RuleConfig)
    report: ReportConfig = Field(default_factory=ReportConfig)

    @field_validator("project_slug")
    @classmethod
    def validate_project_slug(cls, value: str | None) -> str | None:
        if value is not None and not PROJECT_SLUG_PATTERN.fullmatch(value):
            raise ValueError("project_slug 只能包含小写字母、数字和短横线，长度不超过 64")
        return value

    @model_validator(mode="after")
    def validate_dataset_mode(self) -> Self:
        primary, train, test = self.datasets.primary, self.datasets.train, self.datasets.test
        if self.dataset_mode is DatasetMode.SINGLE:
            if primary is None or train is not None or test is not None:
                raise ValueError("single 模式必须且只能配置 datasets.primary")
            if primary.role is not DatasetRole.PRIMARY:
                raise ValueError("datasets.primary.role 必须是 primary")
        else:
            if primary is not None or train is None or test is None:
                raise ValueError("train_test 模式必须配置 train/test，且不能配置 primary")
            if train.role is not DatasetRole.TRAIN or test.role is not DatasetRole.TEST:
                raise ValueError("train/test 的 role 必须与配置位置一致")
        if self.service_mode and self.evidence_mode is EvidenceMode.RAW_LOCAL:
            raise ValueError("service_mode 不允许 raw_local evidence")
        if self.split.strategy is SplitStrategy.GROUP and not self.column_roles.groups:
            raise ValueError("group 划分策略必须配置至少一个 groups 列")
        if self.split.strategy is SplitStrategy.TIME and self.column_roles.time is None:
            raise ValueError("time 划分策略必须配置 time 列")
        if (
            self.split.strategy is SplitStrategy.STRATIFIED
            and self.task_type is TaskType.REGRESSION
        ):
            raise ValueError("regression 不支持 stratified 划分策略")
        return self


class InputFileManifest(StrictModel):
    dataset_role: DatasetRole
    original_filename: str
    sanitized_filename: str
    absolute_path_in_manifest: None = None
    size_bytes: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    format: DatasetFormat
    sheet_name: str | None = None
    rows_loaded: int | None = Field(default=None, ge=0)
    columns_loaded: int | None = Field(default=None, ge=0)
    detected_encoding: str | None = None
    detected_delimiter: str | None = None
    hidden_rows: int = Field(default=0, ge=0)
    hidden_columns: int = Field(default=0, ge=0)
    merged_ranges: int = Field(default=0, ge=0)


class EvidenceItem(StrictModel):
    evidence_type: EvidenceType
    dataset_role: DatasetRole
    row_reference: str | None = None
    column: str | None = None
    masked_value: str | None = None
    value_hash: str | None = None
    description: str
    metadata: dict[str, str | int | float | bool | None] = Field(default_factory=dict)


class Finding(StrictModel):
    finding_id: UUID
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    rule_id: str
    rule_version: str
    title_key: str
    title_rendered: str
    dataset_roles: list[DatasetRole]
    columns: list[str] = Field(default_factory=list)
    severity: Severity
    confidence: Confidence
    status: FindingStatus = FindingStatus.OPEN
    suppression_reason: str | None = None
    summary: str
    impact: str
    recommendation: str
    limitation: str
    metric_name: str | None = None
    metric_value: float | int | str | bool | None = None
    threshold: float | int | str | dict[str, float | int | str | bool] | None = None
    affected_rows: int | None = Field(default=None, ge=0)
    affected_ratio: float | None = Field(default=None, ge=0, le=1)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    requires_user_confirmation: bool = False
    auto_fix_capability: AutoFixCapability = AutoFixCapability.SUGGESTION_ONLY
    tags: list[str] = Field(default_factory=list)
    created_at_utc: datetime

    @field_validator("created_at_utc")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at_utc 必须带时区")
        return value


class ActionItem(StrictModel):
    priority: int = Field(ge=1)
    severity: Severity
    title: str
    action: str
    finding_fingerprints: list[str] = Field(default_factory=list)


class DatasetSummary(StrictModel):
    dataset_role: DatasetRole
    rows: int = Field(ge=0)
    columns: int = Field(ge=0)
    missing_cells: int = Field(ge=0)
    duplicate_rows: int = Field(ge=0)
    target_non_null: int | None = Field(default=None, ge=0)


class RuleExecutionRecord(StrictModel):
    rule_id: str
    rule_version: str
    status: RuleExecutionStatus
    duration_ms: int = Field(ge=0)
    findings_count: int = Field(default=0, ge=0)
    sampled: bool = False
    skipped_reason: str | None = None
    safe_error_code: str | None = None
    severity_override: Severity | None = None
    threshold_override_applied: bool = False


class RunSummary(StrictModel):
    readiness: Readiness
    counts_by_severity: dict[Severity, int]
    total_findings: int = Field(ge=0)
    executed_rules: int = Field(ge=0)
    skipped_rules: int = Field(ge=0)
    failed_rules: int = Field(ge=0)
    top_actions: list[ActionItem] = Field(default_factory=list)
    dataset_summaries: list[DatasetSummary] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class ScanRun(StrictModel):
    run_id: str = Field(min_length=1)
    schema_version: str
    project_name: str
    created_at_utc: datetime
    started_at_utc: datetime
    finished_at_utc: datetime | None = None
    status: RunStatus
    app_version: str
    git_commit: str | None = None
    python_version: str
    platform: str
    config_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    input_manifest: list[InputFileManifest] = Field(default_factory=list)
    rule_manifest: list[RuleExecutionRecord] = Field(default_factory=list)
    summary: RunSummary | None = None
    error: StructuredError | None = None

    @field_validator("created_at_utc", "started_at_utc", "finished_at_utc")
    @classmethod
    def require_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("时间字段必须是带时区的 UTC datetime")
        return value


class PreflightResult(StrictModel):
    """Value-safe structural inspection result for one input."""

    dataset_role: DatasetRole
    filename: str
    size_bytes: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    format: DatasetFormat
    sheet_name: str | None = None
    available_sheets: list[str] = Field(default_factory=list)
    rows: int = Field(ge=0)
    columns: int = Field(ge=0)
    column_names: list[str] = Field(default_factory=list)
    detected_encoding: str | None = None
    detected_delimiter: str | None = None
    formula_cells: int = Field(default=0, ge=0)
    hidden_rows: int = Field(default=0, ge=0)
    hidden_columns: int = Field(default=0, ge=0)
    merged_ranges: int = Field(default=0, ge=0)
    warnings: list[str] = Field(default_factory=list)

    def to_manifest(self) -> InputFileManifest:
        """Convert successful preflight metadata into a manifest entry."""

        return InputFileManifest(
            dataset_role=self.dataset_role,
            original_filename=self.filename,
            sanitized_filename=self.filename,
            size_bytes=self.size_bytes,
            sha256=self.sha256,
            format=self.format,
            sheet_name=self.sheet_name,
            rows_loaded=self.rows,
            columns_loaded=self.columns,
            detected_encoding=self.detected_encoding,
            detected_delimiter=self.detected_delimiter,
            hidden_rows=self.hidden_rows,
            hidden_columns=self.hidden_columns,
            merged_ranges=self.merged_ranges,
        )


class InspectionReport(StrictModel):
    schema_version: str
    project_name: str | None = None
    dataset_mode: DatasetMode | None = None
    results: list[PreflightResult]
    warnings: list[str] = Field(default_factory=list)


class FindingComparison(StrictModel):
    fingerprint: str
    status: ComparisonStatus
    baseline: Finding | None = None
    candidate: Finding | None = None


class ComparisonReport(StrictModel):
    schema_version: str = "1.0"
    baseline_run_id: str
    candidate_run_id: str
    baseline_readiness: Readiness
    candidate_readiness: Readiness
    counts_by_status: dict[ComparisonStatus, int]
    findings: list[FindingComparison]
    config_changed: bool
    rule_catalog_changed: bool
    warnings: list[str] = Field(default_factory=list)
