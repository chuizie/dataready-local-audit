"""CSV preflight behavior and boundary tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from dataready.errors import DataReadyError, ErrorCode
from dataready.hashing import sha256_file
from dataready.models import DatasetFormat, DatasetRole, DatasetSpec, LimitConfig
from dataready.preflight import inspect_file, preflight_dataset


def _csv_spec(
    path: Path,
    *,
    encoding: str | None = None,
    delimiter: str | None = None,
) -> DatasetSpec:
    return DatasetSpec(
        role=DatasetRole.PRIMARY,
        path=path,
        format=DatasetFormat.CSV,
        encoding=encoding,
        delimiter=delimiter,
    )


def test_utf8_sig_and_semicolon_are_detected(tmp_path: Path) -> None:
    path = tmp_path / "中文.csv"
    path.write_text("编号;城市;target\n1;北京;是\n", encoding="utf-8-sig")

    result = preflight_dataset(_csv_spec(path), limits=LimitConfig())

    assert result.detected_encoding == "utf-8-sig"
    assert result.detected_delimiter == ";"
    assert result.rows == 1
    assert result.column_names == ["编号", "城市", "target"]


def test_non_utf8_requires_explicit_confirmation(tmp_path: Path) -> None:
    path = tmp_path / "legacy.csv"
    path.write_bytes("name,city\nAndré,Montréal\n".encode("cp1252"))

    with pytest.raises(DataReadyError) as captured:
        inspect_file(path)

    assert captured.value.code is ErrorCode.INPUT_ENCODING_CONFIRMATION_REQUIRED

    report = inspect_file(path, encoding="cp1252")
    assert report.results[0].rows == 1


def test_invalid_and_incorrect_explicit_encodings_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "legacy.csv"
    path.write_bytes("name\nAndré\n".encode("cp1252"))

    with pytest.raises(DataReadyError) as unknown:
        inspect_file(path, encoding="not-a-real-codec")
    with pytest.raises(DataReadyError) as incorrect:
        inspect_file(path, encoding="ascii")

    assert unknown.value.code is ErrorCode.INPUT_ENCODING_INVALID
    assert incorrect.value.code is ErrorCode.INPUT_ENCODING_INVALID


def test_invalid_delimiter_is_rejected_before_model_creation(csv_path: Path) -> None:
    with pytest.raises(DataReadyError) as captured:
        inspect_file(csv_path, delimiter=":")

    assert captured.value.code is ErrorCode.INPUT_DELIMITER_INVALID


def test_duplicate_headers_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "duplicate.csv"
    path.write_text("id,value,value\n1,2,3\n", encoding="utf-8")

    with pytest.raises(DataReadyError) as captured:
        inspect_file(path)

    assert captured.value.code is ErrorCode.INPUT_DUPLICATE_COLUMNS
    assert "value" not in captured.value.to_structured_error().model_dump_json()


def test_bad_row_is_not_skipped(tmp_path: Path) -> None:
    path = tmp_path / "bad-row.csv"
    path.write_text("id,value,target\n1,2,yes\n2,no\n", encoding="utf-8")

    with pytest.raises(DataReadyError) as captured:
        inspect_file(path)

    assert captured.value.code is ErrorCode.INPUT_CSV_MALFORMED
    assert captured.value.structured.context["record"] == 3


def test_row_limit_stops_streaming(tmp_path: Path) -> None:
    path = tmp_path / "rows.csv"
    path.write_text("id,target\n1,a\n2,b\n", encoding="utf-8")

    with pytest.raises(DataReadyError) as captured:
        preflight_dataset(_csv_spec(path), limits=LimitConfig(max_rows=1))

    assert captured.value.code is ErrorCode.INPUT_ROWS_EXCEEDED


def test_column_limit_is_checked_from_header(tmp_path: Path) -> None:
    path = tmp_path / "wide.csv"
    path.write_text("a,b,c\n1,2,3\n", encoding="utf-8")

    with pytest.raises(DataReadyError) as captured:
        preflight_dataset(_csv_spec(path), limits=LimitConfig(max_columns=2))

    assert captured.value.code is ErrorCode.INPUT_COLUMNS_EXCEEDED


def test_file_size_limit_runs_before_csv_parser(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "large.csv"
    with path.open("wb") as handle:
        handle.seek(1024 * 1024)
        handle.write(b"x")

    def forbidden_parser(*args: Any, **kwargs: Any) -> None:
        pytest.fail("oversize file reached the CSV parser")

    monkeypatch.setattr("dataready.preflight.service.inspect_csv", forbidden_parser)
    with pytest.raises(DataReadyError) as captured:
        preflight_dataset(_csv_spec(path), limits=LimitConfig(max_file_mib=1))

    assert captured.value.code is ErrorCode.INPUT_FILE_TOO_LARGE


def test_preflight_does_not_modify_input(csv_path: Path) -> None:
    before = sha256_file(csv_path)
    result = inspect_file(csv_path).results[0]
    after = sha256_file(csv_path)

    assert before == after == result.sha256


def test_blank_physical_lines_are_reported(tmp_path: Path) -> None:
    path = tmp_path / "blank-lines.csv"
    path.write_text("id,target\n1,a\n\n2,b\n", encoding="utf-8")

    result = inspect_file(path).results[0]

    assert result.rows == 2
    assert any("空白物理行" in warning for warning in result.warnings)


def test_empty_csv_and_missing_header_are_rejected(tmp_path: Path) -> None:
    empty = tmp_path / "empty.csv"
    empty.write_bytes(b"")
    no_header = tmp_path / "no-header.csv"
    no_header.write_text("metadata only\n", encoding="utf-8")

    with pytest.raises(DataReadyError) as empty_error:
        inspect_file(empty)
    with pytest.raises(DataReadyError) as header_error:
        inspect_file(no_header, header_row=2)

    assert empty_error.value.code is ErrorCode.INPUT_EMPTY
    assert header_error.value.code is ErrorCode.INPUT_EMPTY


def test_nul_byte_is_rejected_without_echoing_values(tmp_path: Path) -> None:
    path = tmp_path / "nul.csv"
    path.write_bytes(b"id,target\n1,yes\x00secret\n")

    with pytest.raises(DataReadyError) as captured:
        inspect_file(path)

    assert captured.value.code is ErrorCode.INPUT_CSV_MALFORMED
    assert "secret" not in captured.value.structured.model_dump_json()


def test_single_column_header_only_and_blank_header_warnings(tmp_path: Path) -> None:
    single = tmp_path / "single.csv"
    single.write_text("target\n", encoding="utf-8")
    blank = tmp_path / "blank-header.csv"
    blank.write_text("id,,target\n1,x,yes\n", encoding="utf-8")

    single_result = inspect_file(single).results[0]
    blank_result = inspect_file(blank).results[0]

    assert single_result.columns == 1
    assert any("只有表头" in warning for warning in single_result.warnings)
    assert any("空列名" in warning for warning in blank_result.warnings)


def test_unterminated_quote_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "quote.csv"
    path.write_text('id,target\n1,"unterminated\n', encoding="utf-8")

    with pytest.raises(DataReadyError) as captured:
        inspect_file(path, delimiter=",")

    assert captured.value.code is ErrorCode.INPUT_CSV_MALFORMED
