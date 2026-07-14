"""Rule contracts shared by the registry and isolated executor."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from dataready.ingestion import LoadedDataset
from dataready.models import (
    Confidence,
    DatasetMode,
    DatasetRole,
    Finding,
    InspectionReport,
    ProjectConfig,
    RuleCost,
    RuleExecutionStatus,
    ScanMode,
    Severity,
    TaskType,
)
from dataready.profiling import ProfileBundle


@dataclass(frozen=True, slots=True)
class RuleContext:
    """Read-only inputs available to a rule."""

    config: ProjectConfig
    datasets: dict[DatasetRole, LoadedDataset]
    profiles: ProfileBundle
    inspection: InspectionReport
    created_at_utc: datetime


class RuleSkip(Exception):
    """Expected rule skip carrying a stable execution status."""

    def __init__(self, status: RuleExecutionStatus, reason: str) -> None:
        self.status = status
        self.reason = reason
        super().__init__(reason)


RuleEvaluator = Callable[[RuleContext, "RuleDefinition"], list[Finding]]


@dataclass(frozen=True, slots=True)
class RuleDefinition:
    """Immutable, explicitly registered rule metadata and evaluator."""

    rule_id: str
    code_name: str
    title: str
    version: str
    group: int
    priority: int
    default_severity: Severity
    confidence: Confidence
    cost: RuleCost
    evaluator: RuleEvaluator
    scan_modes: frozenset[ScanMode] = frozenset({ScanMode.QUICK, ScanMode.STANDARD, ScanMode.DEEP})
    task_types: frozenset[TaskType] = frozenset({TaskType.CLASSIFICATION, TaskType.REGRESSION})
    dataset_modes: frozenset[DatasetMode] = frozenset({DatasetMode.SINGLE, DatasetMode.TRAIN_TEST})
    critical: bool = False
    tags: tuple[str, ...] = ()

    @property
    def sort_key(self) -> tuple[int, int, str]:
        return (self.group, self.priority, self.rule_id)

    def is_applicable(self, config: ProjectConfig) -> bool:
        return (
            config.scan_mode in self.scan_modes
            and config.task_type in self.task_types
            and config.dataset_mode in self.dataset_modes
        )
