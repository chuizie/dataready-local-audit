"""Local input/output path policy and filename sanitization."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from dataready.errors import DataReadyError, ErrorCode
from dataready.models import DatasetFormat

REMOTE_PATTERN: Final = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:(?:/{1,2})?")
WINDOWS_DRIVE_PATTERN: Final = re.compile(r"^[a-zA-Z]:[\\/]")
SUPPORTED_SUFFIXES: Final = {".csv": DatasetFormat.CSV, ".xlsx": DatasetFormat.XLSX}
CONTROL_CHARS: Final = re.compile(r"[\x00-\x1f\x7f]+")
SLUG_UNSAFE: Final = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True, slots=True)
class ResolvedInput:
    """A verified local regular file and its supported format."""

    path: Path
    format: DatasetFormat
    filename: str


def _is_remote(raw: str) -> bool:
    return (
        REMOTE_PATTERN.match(raw) is not None and WINDOWS_DRIVE_PATTERN.match(raw) is None
    ) or raw.startswith("\\\\")


def sanitize_filename(name: str) -> str:
    """Return a display-safe basename without control characters."""

    safe = CONTROL_CHARS.sub("_", Path(name).name).strip().rstrip(". ")
    return (safe or "input")[:255]


def slugify(value: str, *, fallback: str = "dataready-project") -> str:
    """Create a bounded ASCII directory slug independent of user filenames."""

    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    slug = SLUG_UNSAFE.sub("-", normalized.lower()).strip("-")
    return (slug or fallback)[:64].strip("-") or fallback


def resolve_input_path(
    raw_path: str | Path,
    *,
    base_dir: Path | None = None,
    expected_format: DatasetFormat | None = None,
) -> ResolvedInput:
    """Resolve and validate a local CSV/XLSX path without opening its content."""

    raw = str(raw_path).strip()
    if _is_remote(raw):
        raise DataReadyError(
            ErrorCode.INPUT_REMOTE_PATH,
            "只允许本地 CSV 或 XLSX 文件。",
            "请使用本机文件路径；远程 URL、URI 和 UNC 路径不受支持。",
        )
    candidate = Path(raw_path).expanduser()
    if not candidate.is_absolute() and base_dir is not None:
        candidate = base_dir / candidate
    if candidate.is_symlink():
        raise DataReadyError(
            ErrorCode.INPUT_SYMLINK,
            "输入路径是符号链接。",
            "请改用实际本地文件路径。",
            context={"filename": sanitize_filename(candidate.name)},
        )
    try:
        resolved = candidate.resolve(strict=True)
    except FileNotFoundError as exc:
        raise DataReadyError(
            ErrorCode.INPUT_NOT_FOUND,
            "找不到输入文件。",
            "请检查数据路径和文件名。",
            context={"filename": sanitize_filename(candidate.name)},
        ) from exc
    except OSError as exc:
        raise DataReadyError(
            ErrorCode.INPUT_READ_FAILED,
            "无法访问输入路径。",
            "请检查文件权限和路径状态。",
            context={"filename": sanitize_filename(candidate.name)},
        ) from exc
    if not resolved.is_file():
        raise DataReadyError(
            ErrorCode.INPUT_NOT_FILE,
            "输入路径不是普通文件。",
            "请指定一个 CSV 或 XLSX 文件。",
            context={"filename": sanitize_filename(resolved.name)},
        )
    detected_format = SUPPORTED_SUFFIXES.get(resolved.suffix.lower())
    if detected_format is None:
        raise DataReadyError(
            ErrorCode.INPUT_UNSUPPORTED_FORMAT,
            "输入格式不受支持。",
            "当前版本只支持 .csv 和 .xlsx；不支持 .xls、.xlsm 或压缩包。",
            context={"filename": sanitize_filename(resolved.name)},
        )
    if expected_format is not None and expected_format is not detected_format:
        raise DataReadyError(
            ErrorCode.INPUT_UNSUPPORTED_FORMAT,
            "配置的 format 与文件扩展名不一致。",
            "请修正 DatasetSpec.format 或选择对应格式的文件。",
            context={
                "filename": sanitize_filename(resolved.name),
                "expected_format": expected_format.value,
                "detected_format": detected_format.value,
            },
        )
    return ResolvedInput(
        path=resolved,
        format=detected_format,
        filename=sanitize_filename(resolved.name),
    )


def resolve_output_path(
    raw_path: str | Path,
    *,
    base_dir: Path | None = None,
    input_paths: Iterable[Path] = (),
) -> Path:
    """Resolve a local output directory and ensure it cannot overwrite an input."""

    raw = str(raw_path).strip()
    if _is_remote(raw):
        raise DataReadyError(
            ErrorCode.OUTPUT_PATH_INVALID,
            "输出目录必须是本地路径。",
            "请使用本机目录，不要使用 URL 或 UNC 路径。",
        )
    candidate = Path(raw_path).expanduser()
    if not candidate.is_absolute() and base_dir is not None:
        candidate = base_dir / candidate
    try:
        resolved = candidate.resolve(strict=False)
    except OSError as exc:
        raise DataReadyError(
            ErrorCode.OUTPUT_PATH_INVALID,
            "无法解析输出目录。",
            "请检查输出路径和父目录权限。",
        ) from exc
    for input_path in input_paths:
        input_resolved = input_path.resolve(strict=True)
        if resolved == input_resolved or input_resolved.is_relative_to(resolved):
            raise DataReadyError(
                ErrorCode.OUTPUT_PATH_INVALID,
                "输出目录会覆盖或包含输入文件。",
                "请选择与输入文件隔离的输出目录。",
            )
    existing_parent = resolved
    while not existing_parent.exists() and existing_parent != existing_parent.parent:
        existing_parent = existing_parent.parent
    if existing_parent.is_symlink():
        raise DataReadyError(
            ErrorCode.OUTPUT_PATH_INVALID,
            "输出目录的父路径是符号链接。",
            "请选择明确的本地输出目录。",
        )
    return resolved
