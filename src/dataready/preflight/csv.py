"""Streaming, value-safe CSV structural preflight."""

from __future__ import annotations

import codecs
import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from charset_normalizer import from_bytes

from dataready.errors import DataReadyError, ErrorCode
from dataready.models import LimitConfig

SAMPLE_BYTES: Final = 65_536
ALLOWED_DELIMITERS: Final = (",", "\t", ";", "|")


@dataclass(frozen=True, slots=True)
class CsvStructure:
    encoding: str
    delimiter: str
    rows: int
    columns: int
    column_names: list[str]
    warnings: list[str]


def _read_sample(path: Path) -> bytes:
    try:
        with path.open("rb") as handle:
            return handle.read(SAMPLE_BYTES)
    except OSError as exc:
        raise DataReadyError(
            ErrorCode.INPUT_READ_FAILED,
            "读取 CSV 样本失败。",
            "请检查文件权限和占用状态。",
            context={"filename": path.name},
        ) from exc


def _normalize_encoding(encoding: str) -> str:
    try:
        return codecs.lookup(encoding).name
    except LookupError as exc:
        raise DataReadyError(
            ErrorCode.INPUT_ENCODING_INVALID,
            "指定的 CSV 编码名称无效。",
            "请使用有效编码，例如 utf-8、utf-8-sig 或 gb18030。",
            context={"encoding": encoding[:80]},
        ) from exc


def _detect_encoding(sample: bytes, explicit: str | None) -> str:
    if explicit is not None:
        encoding = _normalize_encoding(explicit)
        try:
            sample.decode(encoding, errors="strict")
        except UnicodeDecodeError as exc:
            raise DataReadyError(
                ErrorCode.INPUT_ENCODING_INVALID,
                "CSV 样本无法使用已确认的编码解码。",
                "请核对 encoding，DataReady 不会替换或跳过坏字符。",
                context={"encoding": encoding},
            ) from exc
        return encoding
    if sample.startswith(codecs.BOM_UTF8):
        return "utf-8-sig"
    try:
        sample.decode("utf-8", errors="strict")
        return "utf-8"
    except UnicodeDecodeError:
        match = from_bytes(sample).best()
        suggestion = str(match.encoding) if match is not None and match.encoding else "unknown"
        raise DataReadyError(
            ErrorCode.INPUT_ENCODING_CONFIRMATION_REQUIRED,
            "CSV 不是可确认的 UTF-8 编码。",
            "请先核对原文件编码，再通过 encoding 或 --encoding 显式确认。",
            context={"suggested_encoding": suggestion},
        ) from None


def _detect_delimiter(text: str, explicit: str | None) -> tuple[str, list[str]]:
    if explicit is not None:
        if explicit not in ALLOWED_DELIMITERS:
            raise DataReadyError(
                ErrorCode.INPUT_DELIMITER_INVALID,
                "CSV 分隔符不受支持。",
                "请选择逗号、制表符、分号或竖线。",
            )
        return explicit, []
    try:
        dialect = csv.Sniffer().sniff(text, delimiters="".join(ALLOWED_DELIMITERS))
        return dialect.delimiter, []
    except csv.Error:
        first_nonempty = next((line for line in text.splitlines() if line.strip()), "")
        counts = {item: first_nonempty.count(item) for item in ALLOWED_DELIMITERS}
        highest = max(counts.values(), default=0)
        candidates = [item for item, count in counts.items() if count == highest and count > 0]
        if len(candidates) == 1:
            return candidates[0], ["分隔符根据表头确定；数据行仍会进行严格一致性检查。"]
        if first_nonempty and highest == 0:
            return ",", ["未检测到常见分隔符，按单列 CSV 处理。"]
        raise DataReadyError(
            ErrorCode.INPUT_DELIMITER_INVALID,
            "无法可靠识别 CSV 分隔符。",
            "请通过 delimiter 或 --delimiter 显式指定分隔符。",
        ) from None


def _duplicate_columns(columns: list[str]) -> list[str]:
    seen: set[str] = set()
    duplicates: list[str] = []
    for column in columns:
        if column in seen and column not in duplicates:
            duplicates.append(column)
        seen.add(column)
    return duplicates


def inspect_csv(
    path: Path,
    *,
    encoding: str | None,
    delimiter: str | None,
    header_row: int,
    limits: LimitConfig,
) -> CsvStructure:
    """Validate encoding, shape, header uniqueness and row consistency."""

    sample = _read_sample(path)
    if not sample:
        raise DataReadyError(
            ErrorCode.INPUT_EMPTY,
            "CSV 文件为空。",
            "请提供包含表头和数据的文件。",
            context={"filename": path.name},
        )
    selected_encoding = _detect_encoding(sample, encoding)
    try:
        sample_text = sample.decode(selected_encoding, errors="strict")
    except UnicodeDecodeError as exc:
        raise DataReadyError(
            ErrorCode.INPUT_ENCODING_INVALID,
            "CSV 样本解码失败。",
            "请确认 encoding；DataReady 不会替换坏字符。",
            context={"encoding": selected_encoding},
        ) from exc
    if "\x00" in sample_text:
        raise DataReadyError(
            ErrorCode.INPUT_CSV_MALFORMED,
            "CSV 包含 NUL 字节。",
            "请确认文件没有损坏且不是二进制格式。",
            context={"filename": path.name},
        )
    selected_delimiter, warnings = _detect_delimiter(sample_text, delimiter)
    columns: list[str] | None = None
    rows = 0
    blank_lines = 0
    try:
        with path.open("r", encoding=selected_encoding, errors="strict", newline="") as handle:
            reader = csv.reader(handle, delimiter=selected_delimiter, strict=True)
            for record_index, record in enumerate(reader):
                if any("\x00" in cell for cell in record):
                    raise DataReadyError(
                        ErrorCode.INPUT_CSV_MALFORMED,
                        "CSV 包含 NUL 字节。",
                        "请确认文件没有损坏且不是二进制格式。",
                        context={"record": record_index + 1},
                    )
                if record_index < header_row:
                    continue
                if record_index == header_row:
                    columns = record
                    if not columns:
                        raise DataReadyError(
                            ErrorCode.INPUT_EMPTY,
                            "CSV 表头为空。",
                            "请检查 header_row 和源文件表头。",
                            context={"record": reader.line_num},
                        )
                    if len(columns) > limits.max_columns:
                        raise DataReadyError(
                            ErrorCode.INPUT_COLUMNS_EXCEEDED,
                            "CSV 列数超过配置限制。",
                            "请确认输入范围，或在评估资源后调整 max_columns。",
                            context={
                                "columns": len(columns),
                                "max_columns": limits.max_columns,
                            },
                        )
                    duplicates = _duplicate_columns(columns)
                    if duplicates:
                        raise DataReadyError(
                            ErrorCode.INPUT_DUPLICATE_COLUMNS,
                            "CSV 表头存在重复列名。",
                            "请在源数据副本中修复列名后重试。",
                            context={"duplicate_count": len(duplicates)},
                        )
                    if any(not column.strip() for column in columns):
                        warnings.append("表头包含空列名，后续正式扫描前应修复。")
                    continue
                if columns is None:
                    continue
                if not record:
                    blank_lines += 1
                    continue
                if len(record) != len(columns):
                    raise DataReadyError(
                        ErrorCode.INPUT_CSV_MALFORMED,
                        "CSV 数据行列数与表头不一致。",
                        "请修复该记录；DataReady 不会跳过坏行。",
                        context={
                            "record": record_index + 1,
                            "columns": len(record),
                            "expected_columns": len(columns),
                        },
                    )
                rows += 1
                if rows > limits.max_rows:
                    raise DataReadyError(
                        ErrorCode.INPUT_ROWS_EXCEEDED,
                        "CSV 行数超过配置限制。",
                        "请确认输入范围，或在评估资源后调整 max_rows。",
                        context={"rows_at_least": rows, "max_rows": limits.max_rows},
                    )
    except DataReadyError:
        raise
    except UnicodeDecodeError as exc:
        raise DataReadyError(
            ErrorCode.INPUT_ENCODING_INVALID,
            "CSV 在样本之后出现无法解码的字符。",
            "请核对完整文件编码；DataReady 不会替换坏字符。",
            context={"encoding": selected_encoding},
        ) from exc
    except csv.Error as exc:
        raise DataReadyError(
            ErrorCode.INPUT_CSV_MALFORMED,
            "CSV 引号或换行结构无效。",
            "请修复格式；DataReady 不会跳过坏行。",
        ) from exc
    except OSError as exc:
        raise DataReadyError(
            ErrorCode.INPUT_READ_FAILED,
            "读取 CSV 失败。",
            "请检查文件权限和占用状态。",
            context={"filename": path.name},
        ) from exc
    if columns is None:
        raise DataReadyError(
            ErrorCode.INPUT_EMPTY,
            "CSV 不包含指定的表头行。",
            "请检查 header_row。",
            context={"header_row": header_row},
        )
    if rows == 0:
        warnings.append("文件只有表头，没有数据行。")
    if blank_lines:
        warnings.append(f"数据区域包含 {blank_lines} 个空白物理行。")
    return CsvStructure(
        encoding=selected_encoding,
        delimiter=selected_delimiter,
        rows=rows,
        columns=len(columns),
        column_names=columns,
        warnings=warnings,
    )
