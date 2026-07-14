"""Project-level orchestration for phase 1 input preflight."""

from __future__ import annotations

from pathlib import Path

from dataready.config import LoadedProjectConfig
from dataready.errors import DataReadyError, ErrorCode
from dataready.hashing import sha256_file
from dataready.models import (
    DatasetFormat,
    DatasetMode,
    DatasetRole,
    DatasetSpec,
    InspectionReport,
    LimitConfig,
    PreflightResult,
    ProjectConfig,
    ScanMode,
)
from dataready.preflight.csv import inspect_csv
from dataready.preflight.xlsx import inspect_xlsx
from dataready.security import resolve_input_path


def _checked_stat(path: Path) -> tuple[int, int]:
    try:
        stat = path.stat()
    except OSError as exc:
        raise DataReadyError(
            ErrorCode.INPUT_READ_FAILED,
            "无法读取输入文件元数据。",
            "请检查文件权限和占用状态。",
            context={"filename": path.name},
        ) from exc
    return stat.st_size, stat.st_mtime_ns


def preflight_dataset(
    spec: DatasetSpec,
    *,
    limits: LimitConfig,
    base_dir: Path | None = None,
) -> PreflightResult:
    """Preflight one dataset without retaining or logging cell values."""

    resolved = resolve_input_path(
        spec.path,
        base_dir=base_dir,
        expected_format=spec.format,
    )
    size_bytes, mtime_ns = _checked_stat(resolved.path)
    max_file_bytes = limits.max_file_mib * 1024 * 1024
    if size_bytes > max_file_bytes:
        raise DataReadyError(
            ErrorCode.INPUT_FILE_TOO_LARGE,
            "输入文件超过配置大小限制。",
            "请确认文件范围；提高 max_file_mib 前先评估本机资源。",
            context={
                "filename": resolved.filename,
                "size_bytes": size_bytes,
                "max_file_bytes": max_file_bytes,
            },
        )
    if spec.format is DatasetFormat.CSV:
        structure = inspect_csv(
            resolved.path,
            encoding=spec.encoding,
            delimiter=spec.delimiter,
            header_row=spec.header_row,
            limits=limits,
        )
        result_kwargs: dict[str, object] = {
            "sheet_name": None,
            "available_sheets": [],
            "rows": structure.rows,
            "columns": structure.columns,
            "column_names": structure.column_names,
            "detected_encoding": structure.encoding,
            "detected_delimiter": structure.delimiter,
            "formula_cells": 0,
            "warnings": structure.warnings,
        }
    else:
        if spec.sheet_name is None:
            raise DataReadyError(
                ErrorCode.INPUT_XLSX_SHEET_REQUIRED,
                "XLSX 必须显式选择一个工作表。",
                "请设置 sheet_name 或使用 --sheet。",
                context={"filename": resolved.filename},
            )
        xlsx_structure = inspect_xlsx(
            resolved.path,
            sheet_name=spec.sheet_name,
            header_row=spec.header_row,
            limits=limits,
        )
        result_kwargs = {
            "sheet_name": xlsx_structure.sheet_name,
            "available_sheets": xlsx_structure.available_sheets,
            "rows": xlsx_structure.rows,
            "columns": xlsx_structure.columns,
            "column_names": xlsx_structure.column_names,
            "detected_encoding": None,
            "detected_delimiter": None,
            "formula_cells": xlsx_structure.formula_cells,
            "warnings": xlsx_structure.warnings,
        }
    try:
        digest = sha256_file(resolved.path)
    except OSError as exc:
        raise DataReadyError(
            ErrorCode.INPUT_READ_FAILED,
            "计算输入文件哈希失败。",
            "请检查文件权限和占用状态。",
            context={"filename": resolved.filename},
        ) from exc
    final_size, final_mtime_ns = _checked_stat(resolved.path)
    if final_size != size_bytes or final_mtime_ns != mtime_ns:
        raise DataReadyError(
            ErrorCode.INPUT_CHANGED_DURING_READ,
            "输入文件在预检过程中发生变化。",
            "请停止其他写入操作，并对稳定版本重新预检。",
            context={"filename": resolved.filename},
        )
    return PreflightResult(
        dataset_role=spec.role,
        filename=resolved.filename,
        size_bytes=size_bytes,
        sha256=digest,
        format=spec.format,
        **result_kwargs,
    )


def _main_result(config: ProjectConfig, results: list[PreflightResult]) -> PreflightResult:
    role = DatasetRole.PRIMARY if config.dataset_mode is DatasetMode.SINGLE else DatasetRole.TRAIN
    return next(result for result in results if result.dataset_role is role)


def _require_columns(
    *,
    result: PreflightResult,
    columns: set[str],
    role_label: str,
) -> None:
    missing = sorted(columns.difference(result.column_names))
    if missing:
        raise DataReadyError(
            ErrorCode.INPUT_ROLE_MISMATCH,
            f"{role_label} 中配置的列不存在于数据表头。",
            "请核对列名、工作表和 column_roles。",
            context={
                "dataset_role": result.dataset_role.value,
                "missing_columns": missing,
            },
        )


def validate_dataset_contract(
    config: ProjectConfig,
    results: list[PreflightResult],
) -> list[str]:
    """Validate target and configured column roles against inspected headers."""

    main = _main_result(config, results)
    target = config.column_roles.target
    if target not in main.column_names:
        raise DataReadyError(
            ErrorCode.INPUT_TARGET_MISSING,
            "训练数据中不存在目标列。",
            "请核对 column_roles.target、文件版本和工作表。",
            context={"dataset_role": main.dataset_role.value, "target_column": target},
        )
    roles = config.column_roles
    shared_columns = set(
        roles.ids
        + roles.groups
        + roles.ignored
        + roles.categorical_overrides
        + roles.numeric_overrides
        + roles.datetime_overrides
    )
    if roles.time is not None:
        shared_columns.add(roles.time)
    _require_columns(result=main, columns=shared_columns, role_label="训练数据")
    warnings: list[str] = []
    if config.dataset_mode is DatasetMode.TRAIN_TEST:
        test = next(result for result in results if result.dataset_role is DatasetRole.TEST)
        _require_columns(result=test, columns=shared_columns, role_label="测试数据")
        train_features = set(main.column_names) - {target}
        test_features = set(test.column_names) - {target}
        missing_in_test = train_features - test_features
        extra_in_test = test_features - train_features
        if missing_in_test or extra_in_test:
            warnings.append(
                "train/test 特征表头不一致："
                f"test 缺少 {len(missing_in_test)} 列，额外 {len(extra_in_test)} 列；"
                "正式规则阶段将给出结构发现。"
            )
    return warnings


def inspect_project(loaded: LoadedProjectConfig) -> InspectionReport:
    """Preflight every configured dataset and verify cross-field contracts."""

    config = loaded.config
    specs = (
        [config.datasets.primary]
        if config.dataset_mode is DatasetMode.SINGLE
        else [config.datasets.train, config.datasets.test]
    )
    results = [
        preflight_dataset(spec, limits=config.limits, base_dir=loaded.base_dir)
        for spec in specs
        if spec is not None
    ]
    warnings = validate_dataset_contract(config, results)
    if config.scan_mode is ScanMode.DEEP:
        warnings.append("deep 扫描尚未实现；当前命令只完成阶段 1 输入预检。")
    return InspectionReport(
        schema_version=config.schema_version,
        project_name=config.project_name,
        dataset_mode=config.dataset_mode,
        results=results,
        warnings=warnings,
    )


def inspect_project_for_scan(loaded: LoadedProjectConfig) -> InspectionReport:
    """Preflight files while leaving dataset-contract defects to published rules."""

    config = loaded.config
    specs = (
        [config.datasets.primary]
        if config.dataset_mode is DatasetMode.SINGLE
        else [config.datasets.train, config.datasets.test]
    )
    results = [
        preflight_dataset(spec, limits=config.limits, base_dir=loaded.base_dir)
        for spec in specs
        if spec is not None
    ]
    return InspectionReport(
        schema_version=config.schema_version,
        project_name=config.project_name,
        dataset_mode=config.dataset_mode,
        results=results,
        warnings=[],
    )


def inspect_file(
    path: str | Path,
    *,
    sheet_name: str | None = None,
    encoding: str | None = None,
    delimiter: str | None = None,
    header_row: int = 0,
    role: DatasetRole = DatasetRole.PRIMARY,
    limits: LimitConfig | None = None,
) -> InspectionReport:
    """Inspect one file outside a project configuration."""

    resolved = resolve_input_path(path)
    if resolved.format is DatasetFormat.XLSX and sheet_name is None:
        raise DataReadyError(
            ErrorCode.INPUT_XLSX_SHEET_REQUIRED,
            "XLSX 必须显式选择一个工作表。",
            "请使用 --sheet 指定工作表。",
            context={"filename": resolved.filename},
        )
    if delimiter == r"\t":
        delimiter = "\t"
    if delimiter is not None and delimiter not in {",", "\t", ";", "|"}:
        raise DataReadyError(
            ErrorCode.INPUT_DELIMITER_INVALID,
            "CSV 分隔符不受支持。",
            "请选择逗号、制表符、分号或竖线。",
        )
    spec = DatasetSpec(
        role=role,
        path=resolved.path,
        format=resolved.format,
        sheet_name=sheet_name,
        encoding=encoding,
        delimiter=delimiter,
        header_row=header_row,
    )
    result = preflight_dataset(spec, limits=limits or LimitConfig())
    return InspectionReport(schema_version="1.0", results=[result])
