"""Structured error and exit-code tests."""

from dataready.errors import DataReadyError, ErrorCode, ExitCode


def test_error_family_maps_to_stable_exit_code() -> None:
    config_error = DataReadyError(ErrorCode.CONFIG_SCHEMA_INVALID, "bad", "fix")
    input_error = DataReadyError(ErrorCode.INPUT_EMPTY, "bad", "fix")

    assert config_error.exit_code is ExitCode.CONFIG_ERROR
    assert input_error.exit_code is ExitCode.INPUT_ERROR


def test_error_serialization_is_machine_readable() -> None:
    error = DataReadyError(
        ErrorCode.INPUT_FILE_TOO_LARGE,
        "文件过大",
        "降低大小",
        context={"size_bytes": 10},
    ).to_structured_error()

    assert error.model_dump(mode="json")["code"] == "DR-IN-004"
