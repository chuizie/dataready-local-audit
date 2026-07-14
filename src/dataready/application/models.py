"""Application-level scan artifact contracts without source data rows."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from pydantic import Field

from dataready.models import (
    ColumnRoles,
    ComparisonReport,
    DatasetFormat,
    DatasetMode,
    DatasetRole,
    EvidenceMode,
    Finding,
    InspectionReport,
    LimitConfig,
    ProjectConfig,
    ReportConfig,
    ScanMode,
    ScanRun,
    Severity,
    SplitConfig,
    StrictModel,
    TaskType,
    ThresholdConfig,
)
from dataready.profiling import ProfileBundle


class SafeDatasetConfig(StrictModel):
    role: DatasetRole
    filename: str
    format: DatasetFormat
    sheet_name: str | None = None
    encoding: str | None = None
    delimiter: str | None = None
    header_row: int = 0


class SafeRuleConfig(StrictModel):
    enabled: list[str]
    disabled: list[str]
    severity_overrides: dict[str, Severity]
    threshold_override_rule_ids: list[str]
    custom_rule_ids: list[str]
    suppression_count: int = Field(ge=0)
    fail_fast: bool


class EffectiveConfigSummary(StrictModel):
    schema_version: str
    project_name: str
    project_slug: str
    task_type: TaskType
    dataset_mode: DatasetMode
    scan_mode: ScanMode
    locale: str
    random_seed: int
    evidence_mode: EvidenceMode
    service_mode: bool
    datasets: list[SafeDatasetConfig]
    column_roles: ColumnRoles
    split: SplitConfig
    limits: LimitConfig
    thresholds: ThresholdConfig
    rules: SafeRuleConfig
    report: ReportConfig


class AnalysisReport(StrictModel):
    schema_version: str = "1.0"
    rule_catalog_version: str = "1.0.0"
    run: ScanRun
    effective_config: EffectiveConfigSummary
    inspection: InspectionReport
    profiles: ProfileBundle
    findings: list[Finding]
    comparison: ComparisonReport | None = None


@dataclass(frozen=True, slots=True)
class ScanProduct:
    """In-memory output plus trusted local origins used only by writers."""

    report: AnalysisReport
    effective_config: ProjectConfig
    config_path: Path
    input_paths: tuple[Path, ...]
