"""Finding construction and value-safe evidence helpers."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any
from uuid import uuid4

import pandas as pd

from dataready.models import (
    AutoFixCapability,
    Confidence,
    DatasetRole,
    EvidenceItem,
    EvidenceType,
    Finding,
    Severity,
)
from dataready.rules.base import RuleContext, RuleDefinition
from dataready.security import safe_value_hash
from dataready.utilities import canonical_hash


def finding_fingerprint(
    rule_id: str,
    dataset_roles: Sequence[DatasetRole],
    columns: Sequence[str],
    *,
    discriminator: str = "",
) -> str:
    """Build a stable cross-run identity without raw values or volatile metrics."""

    return canonical_hash(
        {
            "rule_id": rule_id,
            "dataset_roles": sorted(role.value for role in dataset_roles),
            "columns": sorted(columns),
            "discriminator": discriminator,
        }
    )


def make_finding(
    context: RuleContext,
    definition: RuleDefinition,
    *,
    dataset_roles: Sequence[DatasetRole],
    columns: Sequence[str] = (),
    severity: Severity | None = None,
    confidence: Confidence | None = None,
    summary: str,
    impact: str,
    recommendation: str,
    limitation: str = "",
    metric_name: str | None = None,
    metric_value: float | int | str | bool | None = None,
    threshold: float | int | str | dict[str, float | int | str | bool] | None = None,
    affected_rows: int | None = None,
    affected_ratio: float | None = None,
    evidence: Sequence[EvidenceItem] = (),
    requires_user_confirmation: bool = False,
    auto_fix_capability: AutoFixCapability = AutoFixCapability.SUGGESTION_ONLY,
    discriminator: str = "",
    tags: Sequence[str] = (),
) -> Finding:
    roles = list(dataset_roles)
    named_columns = list(columns)
    return Finding(
        finding_id=uuid4(),
        fingerprint=finding_fingerprint(
            definition.rule_id,
            roles,
            named_columns,
            discriminator=discriminator,
        ),
        rule_id=definition.rule_id,
        rule_version=definition.version,
        title_key=definition.code_name,
        title_rendered=definition.title,
        dataset_roles=roles,
        columns=named_columns,
        severity=severity or definition.default_severity,
        confidence=confidence or definition.confidence,
        summary=summary,
        impact=impact,
        recommendation=recommendation,
        limitation=limitation,
        metric_name=metric_name,
        metric_value=metric_value,
        threshold=threshold,
        affected_rows=affected_rows,
        affected_ratio=affected_ratio,
        evidence=list(evidence),
        requires_user_confirmation=requires_user_confirmation,
        auto_fix_capability=auto_fix_capability,
        tags=list(dict.fromkeys((*definition.tags, *tags))),
        created_at_utc=context.created_at_utc,
    )


def row_references(
    context: RuleContext,
    role: DatasetRole,
    frame: pd.DataFrame,
    indexes: Iterable[Any],
    *,
    column: str | None = None,
) -> list[EvidenceItem]:
    """Return capped stable/hardened row references without cell values."""

    if context.config.evidence_mode.value == "none":
        return []
    evidence: list[EvidenceItem] = []
    id_columns = [name for name in context.config.column_roles.ids if name in frame.columns]
    limit = context.config.limits.max_evidence_rows_per_finding
    for index in list(indexes)[:limit]:
        if id_columns:
            key = tuple(frame.loc[index, name] for name in id_columns)
            reference = "id:" + safe_value_hash(key, context="row-reference")[:16]
        else:
            reference = "row:" + safe_value_hash(index, context="row-position")[:16]
        evidence.append(
            EvidenceItem(
                evidence_type=EvidenceType.ROW_REFERENCE,
                dataset_role=role,
                row_reference=reference,
                column=column,
                description="脱敏记录引用",
            )
        )
    return evidence


def ratio(numerator: int | float, denominator: int | float) -> float:
    return float(numerator / denominator) if denominator else 0.0
