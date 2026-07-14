"""Isolated deterministic execution, overrides and visible suppressions."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC
from time import perf_counter

from dataready.models import (
    Finding,
    FindingStatus,
    ProjectConfig,
    RuleExecutionRecord,
    RuleExecutionStatus,
    ThresholdConfig,
)
from dataready.rules.base import RuleContext, RuleDefinition, RuleSkip
from dataready.rules.catalog import build_registry
from dataready.rules.registry import RuleRegistry


class RuleEngine:
    """Execute each rule independently and retain a complete rule manifest."""

    def __init__(self, registry: RuleRegistry | None = None) -> None:
        self.registry = registry or build_registry()

    @staticmethod
    def _enabled(config: ProjectConfig, rule_id: str) -> bool:
        enabled = config.rules.enabled
        selected = "*" in enabled or rule_id in enabled
        return selected and rule_id not in config.rules.disabled

    @staticmethod
    def _context_with_threshold_override(
        context: RuleContext, definition: RuleDefinition
    ) -> tuple[RuleContext, bool]:
        override = context.config.rules.threshold_overrides.get(definition.rule_id)
        if not override:
            return context, False
        values = context.config.thresholds.model_dump(mode="python")
        values.update(override)
        thresholds = ThresholdConfig.model_validate(values)
        config = context.config.model_copy(update={"thresholds": thresholds})
        return replace(context, config=config), True

    @staticmethod
    def _apply_policies(
        context: RuleContext,
        definition: RuleDefinition,
        findings: list[Finding],
    ) -> list[Finding]:
        severity_override = context.config.rules.severity_overrides.get(definition.rule_id)
        now = context.created_at_utc.astimezone(UTC)
        result: list[Finding] = []
        for finding in findings:
            updated = (
                finding.model_copy(update={"severity": severity_override})
                if severity_override is not None
                else finding
            )
            for suppression in context.config.rules.suppressions:
                if suppression.rule_id != definition.rule_id:
                    continue
                if suppression.expires_at_utc is not None:
                    expiry = suppression.expires_at_utc
                    if expiry.tzinfo is None or expiry.astimezone(UTC) <= now:
                        continue
                if (
                    suppression.dataset_role is not None
                    and suppression.dataset_role not in updated.dataset_roles
                ):
                    continue
                if suppression.columns and not set(suppression.columns).issubset(updated.columns):
                    continue
                updated = updated.model_copy(
                    update={
                        "status": FindingStatus.SUPPRESSED,
                        "suppression_reason": suppression.reason,
                    }
                )
                break
            result.append(updated)
        return result

    def execute(self, context: RuleContext) -> tuple[list[Finding], list[RuleExecutionRecord]]:
        findings: list[Finding] = []
        records: list[RuleExecutionRecord] = []
        stop = False
        for definition in self.registry.list():
            start = perf_counter()
            status = RuleExecutionStatus.EXECUTED
            skipped_reason = None
            safe_error_code = None
            produced: list[Finding] = []
            threshold_override_applied = False
            if stop:
                status = RuleExecutionStatus.SKIPPED_DEPENDENCY
                skipped_reason = "fail_fast 已在前一条失败规则后停止执行"
            elif not self._enabled(context.config, definition.rule_id):
                status = RuleExecutionStatus.SKIPPED_DISABLED
                skipped_reason = "规则被项目配置关闭"
            elif not definition.is_applicable(context.config):
                status = RuleExecutionStatus.SKIPPED_NOT_APPLICABLE
                skipped_reason = "规则不适用于当前任务、数据模式或扫描模式"
            else:
                try:
                    rule_context, threshold_override_applied = (
                        self._context_with_threshold_override(context, definition)
                    )
                    produced = definition.evaluator(rule_context, definition)
                    produced = self._apply_policies(context, definition, produced)
                    findings.extend(produced)
                except RuleSkip as exc:
                    status = exc.status
                    skipped_reason = exc.reason
                except Exception:
                    status = RuleExecutionStatus.FAILED
                    safe_error_code = "DR-RL-001"
                    skipped_reason = "规则执行失败；详细技术信息仅写入脱敏调试日志。"
                    if context.config.rules.fail_fast:
                        stop = True
            duration_ms = max(0, int((perf_counter() - start) * 1000))
            records.append(
                RuleExecutionRecord(
                    rule_id=definition.rule_id,
                    rule_version=definition.version,
                    status=status,
                    duration_ms=duration_ms,
                    findings_count=len(produced),
                    sampled=(
                        definition.cost.value != "low"
                        and any(
                            profile.statistics_sampled
                            for profile in context.profiles.profiles.values()
                        )
                    ),
                    skipped_reason=skipped_reason,
                    safe_error_code=safe_error_code,
                    severity_override=context.config.rules.severity_overrides.get(
                        definition.rule_id
                    ),
                    threshold_override_applied=threshold_override_applied,
                )
            )
        return findings, records


def critical_rule_ids(registry: RuleRegistry) -> set[str]:
    return {definition.rule_id for definition in registry.list() if definition.critical}
