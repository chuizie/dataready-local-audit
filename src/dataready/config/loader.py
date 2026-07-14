"""Safe YAML loading and Pydantic validation."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from dataready.errors import DataReadyError, ErrorCode, ErrorDetail
from dataready.models import ProjectConfig

MAX_CONFIG_BYTES = 1_048_576


@dataclass(frozen=True, slots=True)
class LoadedProjectConfig:
    """Validated project configuration plus its trusted local origin."""

    config: ProjectConfig
    source_path: Path

    @property
    def base_dir(self) -> Path:
        """Directory used to resolve relative dataset paths."""

        return self.source_path.parent


def _config_path(path: str | Path) -> Path:
    raw = str(path).strip()
    if "://" in raw or raw.lower().startswith(("file:", "data:")):
        raise DataReadyError(
            ErrorCode.INPUT_REMOTE_PATH,
            "配置文件必须是本地路径。",
            "请下载配置文件后使用本地路径。",
        )
    candidate = Path(path).expanduser()
    try:
        resolved = candidate.resolve(strict=True)
    except FileNotFoundError as exc:
        raise DataReadyError(
            ErrorCode.CONFIG_NOT_FOUND,
            "找不到配置文件。",
            "请检查 --config 路径和文件名。",
            context={"filename": candidate.name},
        ) from exc
    except OSError as exc:
        raise DataReadyError(
            ErrorCode.CONFIG_READ_FAILED,
            "无法访问配置文件。",
            "请检查路径权限和文件状态。",
            context={"filename": candidate.name},
        ) from exc
    if not resolved.is_file():
        raise DataReadyError(
            ErrorCode.CONFIG_NOT_FILE,
            "配置路径不是普通文件。",
            "请将 --config 指向 YAML 文件。",
            context={"filename": resolved.name},
        )
    return resolved


def _validation_details(exc: ValidationError) -> list[ErrorDetail]:
    details: list[ErrorDetail] = []
    for item in exc.errors(include_input=False, include_url=False):
        details.append(
            ErrorDetail(
                location=list(item.get("loc", ())),
                error_type=str(item.get("type", "validation_error")),
                message=str(item.get("msg", "配置值无效")),
            )
        )
    return details


def load_project_config(path: str | Path) -> LoadedProjectConfig:
    """Load UTF-8 YAML with safe parsing and strict schema validation."""

    source_path = _config_path(path)
    try:
        size_bytes = source_path.stat().st_size
    except OSError as exc:
        raise DataReadyError(
            ErrorCode.CONFIG_READ_FAILED,
            "无法读取配置文件元数据。",
            "请检查文件权限后重试。",
            context={"filename": source_path.name},
        ) from exc
    if size_bytes > MAX_CONFIG_BYTES:
        raise DataReadyError(
            ErrorCode.CONFIG_TOO_LARGE,
            "配置文件超过 1 MiB 安全限制。",
            "请移除嵌入数据，只保留 DataReady 配置字段。",
            context={"filename": source_path.name, "size_bytes": size_bytes},
        )
    try:
        text = source_path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DataReadyError(
            ErrorCode.CONFIG_ENCODING_INVALID,
            "配置文件不是 UTF-8 编码。",
            "请将 YAML 保存为 UTF-8 或 UTF-8-SIG。",
            context={"filename": source_path.name},
        ) from exc
    except OSError as exc:
        raise DataReadyError(
            ErrorCode.CONFIG_READ_FAILED,
            "读取配置文件失败。",
            "请检查文件权限和占用状态。",
            context={"filename": source_path.name},
        ) from exc
    try:
        raw: Any = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        context: dict[str, str | int | float | bool | None | list[str] | list[int]] = {
            "filename": source_path.name
        }
        if mark is not None:
            context.update({"line": int(mark.line) + 1, "column": int(mark.column) + 1})
        raise DataReadyError(
            ErrorCode.CONFIG_YAML_INVALID,
            "YAML 语法无效。",
            "请根据行列位置修正缩进、冒号或引号。",
            context=context,
        ) from exc
    if not isinstance(raw, dict):
        raise DataReadyError(
            ErrorCode.CONFIG_SCHEMA_INVALID,
            "配置根节点必须是键值映射。",
            "请参考 configs/example_single.yaml。",
            context={"filename": source_path.name},
        )
    try:
        config = ProjectConfig.model_validate(raw)
    except ValidationError as exc:
        raise DataReadyError(
            ErrorCode.CONFIG_SCHEMA_INVALID,
            "配置未通过 DataReady 模型校验。",
            "请按 details 中的字段位置修正配置。",
            details=_validation_details(exc),
            context={"filename": source_path.name},
        ) from exc
    return LoadedProjectConfig(config=config, source_path=source_path)
