"""End-to-end in-memory scan orchestration."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from dataready import get_version
from dataready.application.models import (
    AnalysisReport,
    EffectiveConfigSummary,
    SafeDatasetConfig,
    SafeRuleConfig,
    ScanProduct,
)
from dataready.config import LoadedProjectConfig, load_project_config
from dataready.errors import DataReadyError, ErrorCode
from dataready.ingestion import load_datasets
from dataready.models import (
    EvidenceMode,
    ProjectConfig,
    RunStatus,
    ScanMode,
    ScanRun,
)
from dataready.preflight import inspect_project_for_scan
from dataready.profiling import DatasetProfiler
from dataready.rules import RuleContext, RuleEngine, build_run_summary, critical_rule_ids
from dataready.security import resolve_input_path, slugify
from dataready.storage.manifest import config_hash, environment_manifest


def _effective_config(
    loaded: LoadedProjectConfig,
    *,
    mode: ScanMode | None,
    output_dir: Path | None,
    evidence_mode: EvidenceMode | None,
    include_charts: bool | None,
) -> ProjectConfig:
    values = loaded.config.model_dump(mode="python")
    if mode is not None:
        values["scan_mode"] = mode
    if output_dir is not None:
        values["output_dir"] = output_dir
    if evidence_mode is not None:
        values["evidence_mode"] = evidence_mode
    if include_charts is not None:
        values["report"]["include_charts"] = include_charts
    config = ProjectConfig.model_validate(values)
    if config.scan_mode is ScanMode.DEEP:
        raise DataReadyError(
            ErrorCode.CONFIG_UNSUPPORTED_MODE,
            "deep 扫描在当前 MVP 中尚未实现。",
            "请选择 quick 或 standard；报告不会伪装执行 deep 规则。",
        )
    return config


def _safe_config(config: ProjectConfig) -> EffectiveConfigSummary:
    specs = [
        spec
        for spec in (config.datasets.primary, config.datasets.train, config.datasets.test)
        if spec is not None
    ]
    return EffectiveConfigSummary(
        schema_version=config.schema_version,
        project_name=config.project_name,
        project_slug=config.project_slug or slugify(config.project_name),
        task_type=config.task_type,
        dataset_mode=config.dataset_mode,
        scan_mode=config.scan_mode,
        locale=config.locale,
        random_seed=config.random_seed,
        evidence_mode=config.evidence_mode,
        service_mode=config.service_mode,
        datasets=[
            SafeDatasetConfig(
                role=spec.role,
                filename=spec.path.name,
                format=spec.format,
                sheet_name=spec.sheet_name,
                encoding=spec.encoding,
                delimiter=spec.delimiter,
                header_row=spec.header_row,
            )
            for spec in specs
        ],
        column_roles=config.column_roles,
        split=config.split,
        limits=config.limits,
        thresholds=config.thresholds,
        rules=SafeRuleConfig(
            enabled=config.rules.enabled,
            disabled=config.rules.disabled,
            severity_overrides=config.rules.severity_overrides,
            threshold_override_rule_ids=sorted(config.rules.threshold_overrides),
            custom_rule_ids=[rule.id for rule in config.rules.custom_rules],
            suppression_count=len(config.rules.suppressions),
            fail_fast=config.rules.fail_fast,
        ),
        report=config.report,
    )


def _run_id(now: datetime) -> str:
    return f"{now.strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:8]}"


def scan_project(
    config_path: str | Path,
    *,
    mode: ScanMode | None = None,
    output_dir: Path | None = None,
    evidence_mode: EvidenceMode | None = None,
    include_charts: bool | None = None,
) -> ScanProduct:
    """Run preflight, loading, profiling and all applicable rules in memory."""

    loaded = load_project_config(config_path)
    config = _effective_config(
        loaded,
        mode=mode,
        output_dir=output_dir,
        evidence_mode=evidence_mode,
        include_charts=include_charts,
    )
    effective_loaded = LoadedProjectConfig(config=config, source_path=loaded.source_path)
    started = datetime.now(UTC)
    inspection = inspect_project_for_scan(effective_loaded)
    datasets = load_datasets(effective_loaded, inspection)
    profiles = DatasetProfiler().build(datasets, config)
    engine = RuleEngine()
    context = RuleContext(
        config=config,
        datasets=datasets,
        profiles=profiles,
        inspection=inspection,
        created_at_utc=started,
    )
    findings, records = engine.execute(context)
    summary = build_run_summary(
        findings,
        records,
        profiles,
        critical_rule_ids=critical_rule_ids(engine.registry),
    )
    finished = datetime.now(UTC)
    environment = environment_manifest()
    run = ScanRun(
        run_id=_run_id(started),
        schema_version=config.schema_version,
        project_name=config.project_name,
        created_at_utc=started,
        started_at_utc=started,
        finished_at_utc=finished,
        status=RunStatus.SUCCESS,
        app_version=get_version(),
        python_version=environment["python_version"],
        platform=f"{environment['platform']} {environment['platform_release']}",
        config_hash=config_hash(config),
        input_manifest=[item.to_manifest() for item in inspection.results],
        rule_manifest=records,
        summary=summary,
    )
    input_paths = tuple(
        resolve_input_path(
            spec.path,
            base_dir=effective_loaded.base_dir,
            expected_format=spec.format,
        ).path
        for spec in (config.datasets.primary, config.datasets.train, config.datasets.test)
        if spec is not None
    )
    return ScanProduct(
        report=AnalysisReport(
            run=run,
            effective_config=_safe_config(config),
            inspection=inspection,
            profiles=profiles,
            findings=findings,
        ),
        effective_config=config,
        config_path=loaded.source_path,
        input_paths=input_paths,
    )
