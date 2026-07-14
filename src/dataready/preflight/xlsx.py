"""Defensive XLSX archive and worksheet preflight."""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final

from defusedxml.common import DefusedXmlException
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from dataready.errors import DataReadyError, ErrorCode
from dataready.models import LimitConfig

XML_SCAN_BYTES: Final = 8192
MIN_RATIO_CHECK_BYTES: Final = 1024 * 1024


@dataclass(frozen=True, slots=True)
class XlsxStructure:
    sheet_name: str
    available_sheets: list[str]
    rows: int
    columns: int
    column_names: list[str]
    formula_cells: int
    warnings: list[str]


def _unsafe_member_name(name: str) -> bool:
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    return path.is_absolute() or ".." in path.parts or normalized.startswith("/")


def _inspect_archive(path: Path, limits: LimitConfig) -> None:
    if not zipfile.is_zipfile(path):
        raise DataReadyError(
            ErrorCode.INPUT_XLSX_INVALID,
            "XLSX 不是有效的 Office Open XML 文件。",
            "请确认文件未损坏、未加密且扩展名正确。",
            context={"filename": path.name},
        )
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            if len(members) > limits.max_xlsx_entries:
                raise DataReadyError(
                    ErrorCode.INPUT_XLSX_UNSAFE_ARCHIVE,
                    "XLSX 内部文件数量超过安全限制。",
                    "请确认文件来源并重新导出为普通 XLSX。",
                    context={"entries": len(members), "max_entries": limits.max_xlsx_entries},
                )
            total_uncompressed = sum(member.file_size for member in members)
            max_uncompressed = limits.max_xlsx_uncompressed_mib * 1024 * 1024
            if total_uncompressed > max_uncompressed:
                raise DataReadyError(
                    ErrorCode.INPUT_XLSX_UNSAFE_ARCHIVE,
                    "XLSX 解压后大小超过安全限制。",
                    "请确认文件来源并减少工作簿内容。",
                    context={
                        "uncompressed_bytes": total_uncompressed,
                        "max_uncompressed_bytes": max_uncompressed,
                    },
                )
            lowered_names = {member.filename.lower() for member in members}
            if any("vbaProject.bin".lower() in name for name in lowered_names):
                raise DataReadyError(
                    ErrorCode.INPUT_UNSUPPORTED_FORMAT,
                    "工作簿包含宏内容。",
                    "请另存为不含宏的 .xlsx 文件。",
                )
            if any(name.startswith("xl/externallinks/") for name in lowered_names):
                raise DataReadyError(
                    ErrorCode.INPUT_XLSX_EXTERNAL_LINKS,
                    "工作簿包含外部链接。",
                    "请断开外部链接并另存为独立 XLSX。",
                )
            for member in members:
                if member.flag_bits & 0x1:
                    raise DataReadyError(
                        ErrorCode.INPUT_XLSX_ENCRYPTED,
                        "XLSX 包含加密内容。",
                        "请提供未加密的本地副本。",
                    )
                if _unsafe_member_name(member.filename):
                    raise DataReadyError(
                        ErrorCode.INPUT_XLSX_UNSAFE_ARCHIVE,
                        "XLSX 包含不安全的内部路径。",
                        "请确认文件来源并重新导出。",
                    )
                if member.file_size >= MIN_RATIO_CHECK_BYTES:
                    ratio = member.file_size / max(member.compress_size, 1)
                    if ratio > limits.max_xlsx_compression_ratio:
                        raise DataReadyError(
                            ErrorCode.INPUT_XLSX_UNSAFE_ARCHIVE,
                            "XLSX 内部压缩比超过安全限制。",
                            "请确认文件不是压缩炸弹，并重新导出工作簿。",
                            context={"compression_ratio": round(ratio, 2)},
                        )
                if member.filename.lower().endswith((".xml", ".rels")):
                    with archive.open(member, "r") as xml_stream:
                        prefix = xml_stream.read(XML_SCAN_BYTES).lower()
                    if b"<!doctype" in prefix or b"<!entity" in prefix:
                        raise DataReadyError(
                            ErrorCode.INPUT_XLSX_UNSAFE_ARCHIVE,
                            "XLSX XML 包含被禁止的实体或文档类型声明。",
                            "请确认文件来源并使用可信软件重新导出。",
                        )
    except DataReadyError:
        raise
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        raise DataReadyError(
            ErrorCode.INPUT_XLSX_INVALID,
            "无法安全读取 XLSX 容器。",
            "请确认文件未损坏或加密。",
            context={"filename": path.name},
        ) from exc


def _header_name(value: object) -> str:
    if value is None:
        return ""
    return str(value)


def _duplicates(columns: list[str]) -> int:
    return len(columns) - len(set(columns))


def inspect_xlsx(
    path: Path,
    *,
    sheet_name: str,
    header_row: int,
    limits: LimitConfig,
) -> XlsxStructure:
    """Validate an XLSX archive, selected sheet, shape and unique header."""

    _inspect_archive(path, limits)
    workbook = None
    try:
        workbook = load_workbook(
            path,
            read_only=True,
            data_only=False,
            keep_links=False,
        )
        available_sheets = list(workbook.sheetnames)
        if sheet_name not in available_sheets:
            raise DataReadyError(
                ErrorCode.INPUT_XLSX_SHEET_NOT_FOUND,
                "找不到指定的 XLSX 工作表。",
                "请从 available_sheets 中选择一个工作表。",
                context={"sheet_name": sheet_name, "available_sheets": available_sheets},
            )
        worksheet = workbook[sheet_name]
        if worksheet.max_column > limits.max_columns:
            raise DataReadyError(
                ErrorCode.INPUT_COLUMNS_EXCEEDED,
                "XLSX 工作表列数超过配置限制。",
                "请确认有效区域，或在评估资源后调整 max_columns。",
                context={"columns": worksheet.max_column, "max_columns": limits.max_columns},
            )
        if max(worksheet.max_row - header_row - 1, 0) > limits.max_rows:
            raise DataReadyError(
                ErrorCode.INPUT_ROWS_EXCEEDED,
                "XLSX 工作表行数超过配置限制。",
                "请确认有效区域，或在评估资源后调整 max_rows。",
                context={
                    "rows_at_least": worksheet.max_row - header_row - 1,
                    "max_rows": limits.max_rows,
                },
            )
        columns: list[str] | None = None
        rows = 0
        formula_cells = 0
        blank_gap_seen = False
        nonempty_after_gap = False
        for index, cells in enumerate(worksheet.iter_rows(), start=1):
            values = [cell.value for cell in cells]
            formula_cells += sum(1 for cell in cells if cell.data_type == "f")
            if index <= header_row:
                continue
            if index == header_row + 1:
                while values and values[-1] is None:
                    values.pop()
                columns = [_header_name(value) for value in values]
                if not columns:
                    raise DataReadyError(
                        ErrorCode.INPUT_EMPTY,
                        "XLSX 表头为空。",
                        "请检查 sheet_name 和 header_row。",
                    )
                if len(columns) > limits.max_columns:
                    raise DataReadyError(
                        ErrorCode.INPUT_COLUMNS_EXCEEDED,
                        "XLSX 表头列数超过配置限制。",
                        "请确认有效区域，或调整 max_columns。",
                        context={"columns": len(columns), "max_columns": limits.max_columns},
                    )
                duplicate_count = _duplicates(columns)
                if duplicate_count:
                    raise DataReadyError(
                        ErrorCode.INPUT_DUPLICATE_COLUMNS,
                        "XLSX 表头存在重复列名。",
                        "请在源数据副本中修复列名后重试。",
                        context={"duplicate_count": duplicate_count},
                    )
                continue
            populated = [
                position for position, value in enumerate(values, start=1) if value is not None
            ]
            if not populated:
                blank_gap_seen = True
                continue
            if blank_gap_seen:
                nonempty_after_gap = True
            if populated[-1] > limits.max_columns:
                raise DataReadyError(
                    ErrorCode.INPUT_COLUMNS_EXCEEDED,
                    "XLSX 数据超出允许列范围。",
                    "请检查工作表有效区域和表头。",
                    context={"columns_at_least": populated[-1], "max_columns": limits.max_columns},
                )
            rows += 1
            if rows > limits.max_rows:
                raise DataReadyError(
                    ErrorCode.INPUT_ROWS_EXCEEDED,
                    "XLSX 工作表行数超过配置限制。",
                    "请确认输入范围，或在评估资源后调整 max_rows。",
                    context={"rows_at_least": rows, "max_rows": limits.max_rows},
                )
        if columns is None:
            raise DataReadyError(
                ErrorCode.INPUT_EMPTY,
                "XLSX 不包含指定的表头行。",
                "请检查 sheet_name 和 header_row。",
            )
        warnings: list[str] = []
        if any(not column.strip() for column in columns):
            warnings.append("表头包含空列名，后续正式扫描前应修复。")
        if rows == 0:
            warnings.append("工作表只有表头，没有数据行。")
        if formula_cells:
            warnings.append("工作表包含公式；预检不计算公式，也不保证存在可用缓存值。")
        if nonempty_after_gap:
            warnings.append("工作表数据区域包含空行间隔。")
        return XlsxStructure(
            sheet_name=sheet_name,
            available_sheets=available_sheets,
            rows=rows,
            columns=len(columns),
            column_names=columns,
            formula_cells=formula_cells,
            warnings=warnings,
        )
    except DataReadyError:
        raise
    except (InvalidFileException, DefusedXmlException, KeyError, ValueError, OSError) as exc:
        raise DataReadyError(
            ErrorCode.INPUT_XLSX_INVALID,
            "解析 XLSX 失败。",
            "请确认文件未损坏、未加密并由可信软件导出。",
            context={"filename": path.name},
        ) from exc
    except Exception as exc:
        raise DataReadyError(
            ErrorCode.INPUT_XLSX_INVALID,
            "XLSX 解析器拒绝了该工作簿。",
            "请使用可信软件重新导出为普通 XLSX 后重试。",
            context={"filename": path.name},
        ) from exc
    finally:
        if workbook is not None:
            workbook.close()
