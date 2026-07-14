"""Deterministic readiness and action-list calculation."""

from __future__ import annotations

from collections import Counter

from dataready.models import (
    ActionItem,
    DatasetSummary,
    Finding,
    FindingStatus,
    Readiness,
    RuleExecutionRecord,
    RuleExecutionStatus,
    RunSummary,
    Severity,
)
from dataready.profiling import ProfileBundle

SEVERITY_RANK = {
    Severity.BLOCKER: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
    Severity.INFO: 4,
}


def calculate_readiness(
    findings: list[Finding],
    records: list[RuleExecutionRecord],
    *,
    critical_rule_ids: set[str],
) -> Readiness:
    active = [finding for finding in findings if finding.status is not FindingStatus.SUPPRESSED]
    if any(finding.severity is Severity.BLOCKER for finding in active):
        return Readiness.FAIL
    failed_critical = any(
        record.status is RuleExecutionStatus.FAILED and record.rule_id in critical_rule_ids
        for record in records
    )
    if failed_critical or any(finding.severity is Severity.HIGH for finding in active):
        return Readiness.CONDITIONAL_PASS
    return Readiness.PASS


def build_run_summary(
    findings: list[Finding],
    records: list[RuleExecutionRecord],
    profiles: ProfileBundle,
    *,
    critical_rule_ids: set[str],
) -> RunSummary:
    active = [finding for finding in findings if finding.status is not FindingStatus.SUPPRESSED]
    counts = Counter(finding.severity for finding in active)
    ordered = sorted(
        active,
        key=lambda item: (
            SEVERITY_RANK[item.severity],
            item.rule_id,
            item.fingerprint,
        ),
    )
    actions = [
        ActionItem(
            priority=index,
            severity=finding.severity,
            title=finding.title_rendered,
            action=finding.recommendation,
            finding_fingerprints=[finding.fingerprint],
        )
        for index, finding in enumerate(ordered[:10], start=1)
    ]
    failed = sum(record.status is RuleExecutionStatus.FAILED for record in records)
    skipped = sum(
        record.status
        in {
            RuleExecutionStatus.SKIPPED_NOT_APPLICABLE,
            RuleExecutionStatus.SKIPPED_DISABLED,
            RuleExecutionStatus.SKIPPED_DEPENDENCY,
        }
        for record in records
    )
    limitations = list(profiles.limitations)
    if failed:
        limitations.append(f"{failed} 条规则执行失败，相关结论存在覆盖限制。")
    dataset_summaries = [
        DatasetSummary(
            dataset_role=role,
            rows=profile.rows,
            columns=profile.columns,
            missing_cells=profile.missing_cells,
            duplicate_rows=profile.duplicate_rows,
            target_non_null=(
                profile.column_profiles[profile.target_column].non_null_count
                if profile.target_column in profile.column_profiles
                else None
            ),
        )
        for role, profile in sorted(profiles.profiles.items(), key=lambda item: item[0].value)
    ]
    return RunSummary(
        readiness=calculate_readiness(
            findings,
            records,
            critical_rule_ids=critical_rule_ids,
        ),
        counts_by_severity={severity: counts.get(severity, 0) for severity in Severity},
        total_findings=len(active),
        executed_rules=sum(record.status is RuleExecutionStatus.EXECUTED for record in records),
        skipped_rules=skipped,
        failed_rules=failed,
        top_actions=actions,
        dataset_summaries=dataset_summaries,
        limitations=limitations,
    )
