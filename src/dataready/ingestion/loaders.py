"""Read-only CSV/XLSX loading into detached pandas DataFrames."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import cast

import pandas as pd

from dataready.config import LoadedProjectConfig
from dataready.errors import DataReadyError, ErrorCode
from dataready.models import (
    DatasetFormat,
    DatasetRole,
    DatasetSpec,
    InspectionReport,
    PreflightResult,
)
from dataready.security import resolve_input_path


@dataclass(frozen=True, slots=True)
class LoadedDataset:
    """One loaded frame plus immutable provenance contracts."""

    role: DatasetRole
    frame: pd.DataFrame
    spec: DatasetSpec
    preflight: PreflightResult
    resolved_path: Path


def _load_csv(path: Path, spec: DatasetSpec, preflight: PreflightResult) -> pd.DataFrame:
    try:
        return pd.read_csv(
            path,
            encoding=preflight.detected_encoding or spec.encoding or "utf-8",
            sep=preflight.detected_delimiter or spec.delimiter or ",",
            header=spec.header_row,
            na_values=spec.na_values or None,
            keep_default_na=True,
            decimal=spec.decimal,
            thousands=spec.thousands,
            low_memory=False,
            on_bad_lines="error",
        )
    except (OSError, UnicodeError, pd.errors.ParserError, ValueError) as exc:
        raise DataReadyError(
            ErrorCode.INPUT_READ_FAILED,
            "CSV 预检后加载失败。",
            "请确认文件在预检后未变化，并检查编码或分隔符。",
            context={"filename": preflight.filename},
            cause_type=type(exc).__name__,
        ) from exc


def _load_xlsx(path: Path, spec: DatasetSpec, preflight: PreflightResult) -> pd.DataFrame:
    try:
        return cast(
            pd.DataFrame,
            pd.read_excel(
                path,
                sheet_name=spec.sheet_name,
                header=spec.header_row,
                na_values=spec.na_values or None,
                keep_default_na=True,
                engine="openpyxl",
            ),
        )
    except (OSError, ValueError, TypeError, ImportError) as exc:
        raise DataReadyError(
            ErrorCode.INPUT_READ_FAILED,
            "XLSX 预检后加载失败。",
            "请确认文件在预检后未变化并重新导出工作簿。",
            context={"filename": preflight.filename},
            cause_type=type(exc).__name__,
        ) from exc


def _load_one(
    spec: DatasetSpec,
    preflight: PreflightResult,
    *,
    base_dir: Path,
) -> LoadedDataset:
    resolved = resolve_input_path(spec.path, base_dir=base_dir, expected_format=spec.format)
    frame = (
        _load_csv(resolved.path, spec, preflight)
        if spec.format is DatasetFormat.CSV
        else _load_xlsx(resolved.path, spec, preflight)
    )
    frame.columns = pd.Index([str(column) for column in frame.columns])
    if len(frame) != preflight.rows or len(frame.columns) != preflight.columns:
        raise DataReadyError(
            ErrorCode.INPUT_CHANGED_DURING_READ,
            "加载结果与输入预检结构不一致。",
            "请停止其他写入操作，并重新运行完整扫描。",
            context={
                "filename": preflight.filename,
                "rows": len(frame),
                "columns": len(frame.columns),
            },
        )
    frame = frame.set_flags(allows_duplicate_labels=False)
    return LoadedDataset(
        role=spec.role,
        frame=frame,
        spec=spec,
        preflight=preflight,
        resolved_path=resolved.path,
    )


def load_datasets(
    loaded_config: LoadedProjectConfig,
    inspection: InspectionReport,
) -> dict[DatasetRole, LoadedDataset]:
    """Load all preflighted project datasets without modifying source files."""

    config = loaded_config.config
    specs = {
        spec.role: spec
        for spec in (config.datasets.primary, config.datasets.train, config.datasets.test)
        if spec is not None
    }
    preflight_by_role = {item.dataset_role: item for item in inspection.results}
    datasets: dict[DatasetRole, LoadedDataset] = {}
    for role, spec in specs.items():
        preflight = preflight_by_role.get(role)
        if preflight is None:
            raise DataReadyError(
                ErrorCode.INPUT_READ_FAILED,
                "缺少数据集预检结果。",
                "请从完整 ScanService 流程加载数据。",
                context={"dataset_role": role.value},
            )
        datasets[role] = _load_one(spec, preflight, base_dir=loaded_config.base_dir)
    return datasets
