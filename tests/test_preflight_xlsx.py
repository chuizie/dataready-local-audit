"""XLSX preflight and archive security tests."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from openpyxl import Workbook

from dataready.errors import DataReadyError, ErrorCode
from dataready.hashing import sha256_file
from dataready.models import LimitConfig
from dataready.preflight import inspect_file


def _workbook(path: Path, headers: list[object], rows: list[list[object]]) -> Path:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "数据"
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    workbook.save(path)
    workbook.close()
    return path


def test_valid_xlsx_selected_sheet_and_formula_warning(tmp_path: Path) -> None:
    path = _workbook(
        tmp_path / "sample.xlsx",
        ["编号", "feature", "target"],
        [[1, "=1+1", "yes"], [2, 3, "no"]],
    )

    result = inspect_file(path, sheet_name="数据").results[0]

    assert result.rows == 2
    assert result.columns == 3
    assert result.formula_cells == 1
    assert result.available_sheets == ["数据"]
    assert any("公式" in warning for warning in result.warnings)


def test_xlsx_requires_explicit_sheet(tmp_path: Path) -> None:
    path = _workbook(tmp_path / "sample.xlsx", ["id", "target"], [[1, "yes"]])

    with pytest.raises(DataReadyError) as captured:
        inspect_file(path)

    assert captured.value.code is ErrorCode.INPUT_XLSX_SHEET_REQUIRED


def test_unknown_sheet_returns_available_sheets(tmp_path: Path) -> None:
    path = _workbook(tmp_path / "sample.xlsx", ["id", "target"], [[1, "yes"]])

    with pytest.raises(DataReadyError) as captured:
        inspect_file(path, sheet_name="missing")

    assert captured.value.code is ErrorCode.INPUT_XLSX_SHEET_NOT_FOUND
    assert captured.value.structured.context["available_sheets"] == ["数据"]


def test_duplicate_xlsx_headers_are_rejected(tmp_path: Path) -> None:
    path = _workbook(tmp_path / "duplicate.xlsx", ["id", "value", "value"], [[1, 2, 3]])

    with pytest.raises(DataReadyError) as captured:
        inspect_file(path, sheet_name="数据")

    assert captured.value.code is ErrorCode.INPUT_DUPLICATE_COLUMNS


def test_corrupt_xlsx_has_structured_error(tmp_path: Path) -> None:
    path = tmp_path / "corrupt.xlsx"
    path.write_bytes(b"not-a-zip")

    with pytest.raises(DataReadyError) as captured:
        inspect_file(path, sheet_name="数据")

    assert captured.value.code is ErrorCode.INPUT_XLSX_INVALID


def test_archive_path_traversal_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "unsafe.xlsx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("../outside.xml", "<root />")

    with pytest.raises(DataReadyError) as captured:
        inspect_file(path, sheet_name="数据")

    assert captured.value.code is ErrorCode.INPUT_XLSX_UNSAFE_ARCHIVE


def test_external_links_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "external.xlsx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("xl/externalLinks/externalLink1.xml", "<root />")

    with pytest.raises(DataReadyError) as captured:
        inspect_file(path, sheet_name="数据")

    assert captured.value.code is ErrorCode.INPUT_XLSX_EXTERNAL_LINKS


def test_dangerous_xml_declaration_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "entity.xlsx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("xl/workbook.xml", "<!DOCTYPE x [<!ENTITY e 'x'>]><x />")

    with pytest.raises(DataReadyError) as captured:
        inspect_file(path, sheet_name="数据")

    assert captured.value.code is ErrorCode.INPUT_XLSX_UNSAFE_ARCHIVE


def test_xlsx_preflight_does_not_modify_input(tmp_path: Path) -> None:
    path = _workbook(tmp_path / "sample.xlsx", ["id", "target"], [[1, "yes"]])
    before = sha256_file(path)

    result = inspect_file(path, sheet_name="数据").results[0]

    assert before == result.sha256 == sha256_file(path)


def test_macro_member_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "macro.xlsx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("xl/vbaProject.bin", b"macro")

    with pytest.raises(DataReadyError) as captured:
        inspect_file(path, sheet_name="数据")

    assert captured.value.code is ErrorCode.INPUT_UNSUPPORTED_FORMAT


def test_archive_entry_limit_is_enforced(tmp_path: Path) -> None:
    path = tmp_path / "entries.xlsx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("one.xml", "<x />")
        archive.writestr("two.xml", "<x />")

    with pytest.raises(DataReadyError) as captured:
        inspect_file(path, sheet_name="数据", limits=LimitConfig(max_xlsx_entries=1))

    assert captured.value.code is ErrorCode.INPUT_XLSX_UNSAFE_ARCHIVE


def test_archive_uncompressed_size_and_ratio_limits_are_enforced(tmp_path: Path) -> None:
    large = tmp_path / "large.xlsx"
    with zipfile.ZipFile(large, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("xl/large.bin", b"x" * (1024 * 1024 + 1))
    compressed = tmp_path / "compressed.xlsx"
    with zipfile.ZipFile(compressed, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/repeated.bin", b"0" * (1024 * 1024))

    with pytest.raises(DataReadyError) as size_error:
        inspect_file(
            large,
            sheet_name="数据",
            limits=LimitConfig(max_xlsx_uncompressed_mib=1),
        )
    with pytest.raises(DataReadyError) as ratio_error:
        inspect_file(
            compressed,
            sheet_name="数据",
            limits=LimitConfig(max_xlsx_compression_ratio=2),
        )

    assert size_error.value.code is ErrorCode.INPUT_XLSX_UNSAFE_ARCHIVE
    assert ratio_error.value.code is ErrorCode.INPUT_XLSX_UNSAFE_ARCHIVE


def test_xlsx_row_and_column_limits_are_enforced(tmp_path: Path) -> None:
    wide = _workbook(tmp_path / "wide.xlsx", ["a", "b", "c"], [[1, 2, 3]])
    tall = _workbook(tmp_path / "tall.xlsx", ["id"], [[1], [2]])

    with pytest.raises(DataReadyError) as column_error:
        inspect_file(wide, sheet_name="数据", limits=LimitConfig(max_columns=2))
    with pytest.raises(DataReadyError) as row_error:
        inspect_file(tall, sheet_name="数据", limits=LimitConfig(max_rows=1))

    assert column_error.value.code is ErrorCode.INPUT_COLUMNS_EXCEEDED
    assert row_error.value.code is ErrorCode.INPUT_ROWS_EXCEEDED


def test_xlsx_empty_header_is_rejected(tmp_path: Path) -> None:
    path = _workbook(tmp_path / "empty-header.xlsx", [], [[1]])

    with pytest.raises(DataReadyError) as captured:
        inspect_file(path, sheet_name="数据")

    assert captured.value.code is ErrorCode.INPUT_EMPTY


def test_xlsx_blank_header_empty_data_and_row_gap_warnings(tmp_path: Path) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "数据"
    sheet.append(["id", None, "target"])
    sheet.append([1, "x", "yes"])
    sheet.append([None, None, None])
    sheet.append([2, "y", "no"])
    path = tmp_path / "warnings.xlsx"
    workbook.save(path)
    workbook.close()

    result = inspect_file(path, sheet_name="数据").results[0]
    header_only = _workbook(tmp_path / "header-only.xlsx", ["id", "target"], [])
    header_only_result = inspect_file(header_only, sheet_name="数据").results[0]

    assert any("空列名" in warning for warning in result.warnings)
    assert any("空行间隔" in warning for warning in result.warnings)
    assert any("只有表头" in warning for warning in header_only_result.warnings)


def test_valid_zip_with_invalid_workbook_is_structured(tmp_path: Path) -> None:
    path = tmp_path / "invalid-package.xlsx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("docProps/core.xml", "<core />")

    with pytest.raises(DataReadyError) as captured:
        inspect_file(path, sheet_name="数据")

    assert captured.value.code is ErrorCode.INPUT_XLSX_INVALID
