"""Complete local-only DataReady command line interface."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from enum import StrEnum
from pathlib import Path
from typing import Any, NoReturn, Optional, cast

import pandas as pd
import typer
import yaml
from pydantic import ValidationError

from dataready import get_version
from dataready.application import AnalysisReport, rescan_project, scan_project
from dataready.config import load_project_config
from dataready.errors import DataReadyError, ErrorCode, StructuredError
from dataready.models import (
    DatasetMode,
    DatasetRole,
    EvidenceMode,
    FindingStatus,
    InspectionReport,
    LimitConfig,
    ScanMode,
    Severity,
    TaskType,
)
from dataready.preflight import inspect_file, inspect_project
from dataready.reporting import render_html_report, render_scan_product
from dataready.rules import build_registry
from dataready.security import resolve_input_path, slugify

app = typer.Typer(
    name="dataready",
    help="DataReady 本地建模前数据体检与离线报告。",
    no_args_is_help=True,
    invoke_without_command=True,
    pretty_exceptions_enable=False,
    add_completion=False,
)
rules_app = typer.Typer(help="查看版本化规则目录。", no_args_is_help=True)
report_app = typer.Typer(help="重新渲染已验证的报告模型。", no_args_is_help=True)
app.add_typer(rules_app, name="rules")
app.add_typer(report_app, name="report")


class FailOn(StrEnum):
    BLOCKER = "blocker"
    HIGH = "high"
    NEVER = "never"


def _json_text(payload: object) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2, default=str)


def _emit_error(error: StructuredError, *, json_output: bool) -> None:
    if json_output:
        typer.echo(
            _json_text({"ok": False, "error": error.model_dump(mode="json")}),
            err=True,
        )
        return
    typer.echo(f"[{error.code}] {error.message}", err=True)
    for detail in error.details:
        location = ".".join(str(item) for item in detail.location) or "config"
        typer.echo(f"  - {location}: {detail.message}", err=True)
    typer.echo(f"建议：{error.suggestion}", err=True)


def _fail(
    exc: DataReadyError,
    *,
    json_output: bool,
    exit_code: int,
) -> NoReturn:
    _emit_error(exc.to_structured_error(), json_output=json_output)
    raise typer.Exit(code=exit_code)


def _fail_internal(*, json_output: bool, exit_code: int = 4) -> NoReturn:
    error = StructuredError(
        code=ErrorCode.INTERNAL_ERROR,
        message="DataReady 遇到未预期的内部错误。",
        suggestion="请使用不含真实数据的最小样例复现并提交错误报告。",
    )
    _emit_error(error, json_output=json_output)
    raise typer.Exit(code=exit_code)


@app.callback()
def main(
    version_option: bool = typer.Option(
        False,
        "--version",
        help="显示版本并退出。",
        is_eager=True,
    ),
) -> None:
    """DataReady local CLI."""

    if version_option:
        typer.echo(f"DataReady {get_version()}")
        raise typer.Exit(code=0)


@app.command()
def version(json_output: bool = typer.Option(False, "--json", help="输出 JSON。")) -> None:
    """显示 DataReady 版本。"""

    if json_output:
        typer.echo(_json_text({"ok": True, "name": "DataReady", "version": get_version()}))
    else:
        typer.echo(f"DataReady {get_version()}")


def _init_payload(directory: Path, mode: DatasetMode, task: TaskType) -> dict[str, Any]:
    project_name = directory.name or "DataReady Project"
    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "project_name": project_name,
        "project_slug": slugify(project_name),
        "task_type": task.value,
        "dataset_mode": mode.value,
        "scan_mode": "standard",
        "locale": "zh_CN",
        "random_seed": 42,
        "evidence_mode": "masked",
        "output_dir": "./output",
        "column_roles": {"target": "target", "ids": [], "ignored": []},
        "split": {"strategy": "unknown"},
        "rules": {"enabled": ["*"], "disabled": [], "custom_rules": []},
    }
    if mode is DatasetMode.SINGLE:
        payload["datasets"] = {
            "primary": {
                "role": "primary",
                "path": "data.csv",
                "format": "csv",
                "encoding": "utf-8",
                "delimiter": ",",
            }
        }
    else:
        payload["datasets"] = {
            "train": {
                "role": "train",
                "path": "train.csv",
                "format": "csv",
                "encoding": "utf-8",
                "delimiter": ",",
            },
            "test": {
                "role": "test",
                "path": "test.csv",
                "format": "csv",
                "encoding": "utf-8",
                "delimiter": ",",
            },
        }
    return payload


@app.command("init")
def init_command(
    directory: Path = typer.Option(Path("."), "--dir", help="项目目录。"),
    mode: DatasetMode = typer.Option(DatasetMode.SINGLE, "--mode"),
    task: TaskType = typer.Option(TaskType.CLASSIFICATION, "--task"),
    force: bool = typer.Option(False, "--force", help="覆盖由 init 管理的已有模板文件。"),
) -> None:
    """创建配置模板、输入说明和项目忽略文件。"""

    try:
        target = directory.expanduser().resolve(strict=False)
        if target.exists() and target.is_symlink():
            raise DataReadyError(
                ErrorCode.OUTPUT_PATH_INVALID,
                "项目目录不能是符号链接。",
                "请选择明确的本地目录。",
            )
        target.mkdir(parents=True, exist_ok=True)
        files = {
            target / "dataready.yaml": yaml.safe_dump(
                _init_payload(target, mode, task), allow_unicode=True, sort_keys=False
            ),
            target / "README_INPUT.md": (
                "# DataReady 输入说明\n\n"
                "将本地 CSV/XLSX 放在此目录或在 `dataready.yaml` 中填写路径。\n\n"
                "- 不要提交真实敏感数据。\n"
                "- XLSX 必须明确 `sheet_name`。\n"
                "- DataReady 不覆盖原始文件。\n"
            ),
            target / ".gitignore": "output/\n.dataready-temp/\n*.local.yaml\n",
        }
        existing = [path.name for path in files if path.exists()]
        if existing and not force:
            raise DataReadyError(
                ErrorCode.OUTPUT_ALREADY_EXISTS,
                "项目模板文件已存在，默认拒绝覆盖。",
                "使用新的目录，或确认后传入 --force。",
                context={"existing_files": existing},
            )
        for path, content in files.items():
            path.write_text(content, encoding="utf-8")
        typer.echo(f"已创建 DataReady 项目：{target}")
    except DataReadyError as exc:
        _fail(exc, json_output=False, exit_code=2)
    except Exception:
        _fail_internal(json_output=False)


def _validate_paths(config_path: Path) -> None:
    loaded = load_project_config(config_path)
    for spec in (
        loaded.config.datasets.primary,
        loaded.config.datasets.train,
        loaded.config.datasets.test,
    ):
        if spec is not None:
            resolve_input_path(
                spec.path,
                base_dir=loaded.base_dir,
                expected_format=spec.format,
            )


@app.command("validate-config")
def validate_config(
    config_path: Path = typer.Option(..., "--config", "-c", help="YAML 配置路径。"),
    json_output: bool = typer.Option(False, "--json", help="输出 JSON。"),
) -> None:
    """校验 Pydantic schema、路径、列角色和自定义规则。"""

    try:
        loaded = load_project_config(config_path)
        _validate_paths(config_path)
        config = loaded.config
        warnings = []
        if config.scan_mode is ScanMode.DEEP:
            warnings.append("deep 扫描尚未实现；正式 scan 请选择 quick 或 standard。")
        payload: dict[str, Any] = {
            "ok": True,
            "schema_version": config.schema_version,
            "project_name": config.project_name,
            "task_type": config.task_type.value,
            "dataset_mode": config.dataset_mode.value,
            "scan_mode": config.scan_mode.value,
            "dataset_roles": [
                spec.role.value
                for spec in (config.datasets.primary, config.datasets.train, config.datasets.test)
                if spec is not None
            ],
            "warnings": warnings,
        }
        if json_output:
            typer.echo(_json_text(payload))
        else:
            typer.echo(f"配置有效：{config.project_name}")
            typer.echo(
                f"任务={config.task_type.value}，模式={config.dataset_mode.value}，"
                f"扫描={config.scan_mode.value}"
            )
            for warning in warnings:
                typer.echo(f"警告：{warning}")
    except DataReadyError as exc:
        _fail(exc, json_output=json_output, exit_code=2)
    except Exception:
        _fail_internal(json_output=json_output)


def _preview_types(
    path: Path,
    report: InspectionReport,
    *,
    sheet: str | None,
    max_rows: int,
) -> dict[str, str]:
    result = report.results[0]
    if result.format.value == "csv":
        frame = pd.read_csv(
            path,
            encoding=result.detected_encoding or "utf-8",
            sep=result.detected_delimiter or ",",
            nrows=max_rows,
        )
    else:
        frame = cast(
            pd.DataFrame,
            pd.read_excel(path, sheet_name=sheet, nrows=max_rows, engine="openpyxl"),
        )
    return {str(column): str(frame[column].dtype) for column in frame.columns}


def _emit_inspection(
    report: InspectionReport,
    *,
    json_output: bool,
    inferred_types: dict[str, str] | None = None,
) -> None:
    if json_output:
        typer.echo(
            _json_text(
                {
                    "ok": True,
                    "inspection": report.model_dump(mode="json"),
                    "preview_inferred_types": inferred_types or {},
                }
            )
        )
        return
    if report.project_name:
        typer.echo(f"项目：{report.project_name}")
    for result in report.results:
        typer.echo(
            f"[{result.dataset_role.value}] {result.filename}: "
            f"{result.rows} 行 x {result.columns} 列，SHA-256={result.sha256}"
        )
        if result.sheet_name:
            typer.echo(f"工作表：{result.sheet_name}")
        if result.detected_encoding:
            delimiter = "\\t" if result.detected_delimiter == "\t" else result.detected_delimiter
            typer.echo(f"编码={result.detected_encoding}，分隔符={delimiter!r}")
        typer.echo("列名：" + ", ".join(result.column_names))
        if inferred_types:
            typer.echo("预览类型：" + ", ".join(f"{k}={v}" for k, v in inferred_types.items()))
        for warning in result.warnings:
            typer.echo(f"警告：{warning}")
    typer.echo("说明：inspect 仅完成结构和预览类型检查，不生成正式 readiness 结论。")


@app.command("inspect")
def inspect_command(
    path: Optional[Path] = typer.Argument(None, help="兼容形式：直接预检的 CSV/XLSX。"),
    file_path: Optional[Path] = typer.Option(None, "--file", help="本地 CSV/XLSX。"),
    config_path: Optional[Path] = typer.Option(None, "--config", "-c", help="项目配置。"),
    sheet: Optional[str] = typer.Option(None, "--sheet", help="XLSX 工作表。"),
    encoding: Optional[str] = typer.Option(None, "--encoding", help="明确确认 CSV 编码。"),
    delimiter: Optional[str] = typer.Option(None, "--delimiter", help=r"CSV 分隔符。"),
    header_row: int = typer.Option(0, "--header-row", min=0),
    role: DatasetRole = typer.Option(DatasetRole.PRIMARY, "--role"),
    max_file_mib: int = typer.Option(50, "--max-file-mib", min=1),
    max_rows: int = typer.Option(500_000, "--max-rows", min=1),
    max_columns: int = typer.Option(100, "--max-columns", min=1),
    max_preview_rows: int = typer.Option(20, "--max-preview-rows", min=1, max=1000),
    json_output: bool = typer.Option(False, "--json", help="输出 JSON。"),
) -> None:
    """预检文件可读性、结构、哈希和预览类型，不生成 readiness。"""

    try:
        direct = file_path or path
        if path is not None and file_path is not None:
            raise DataReadyError(
                ErrorCode.CONFIG_SCHEMA_INVALID,
                "不能同时使用位置文件参数和 --file。",
                "请选择其中一种文件参数形式。",
            )
        if (direct is None) == (config_path is None):
            raise DataReadyError(
                ErrorCode.CONFIG_SCHEMA_INVALID,
                "必须且只能提供 --file（或位置路径）或 --config。",
                "直接预检使用 --file PATH；项目预检使用 --config PATH。",
            )
        inferred = None
        if config_path is not None:
            report = inspect_project(load_project_config(config_path))
        else:
            assert direct is not None
            limits = LimitConfig(
                max_file_mib=max_file_mib,
                max_rows=max_rows,
                max_columns=max_columns,
            )
            report = inspect_file(
                direct,
                sheet_name=sheet,
                encoding=encoding,
                delimiter="\t" if delimiter == r"\t" else delimiter,
                header_row=header_row,
                role=role,
                limits=limits,
            )
            inferred = _preview_types(
                direct,
                report,
                sheet=sheet,
                max_rows=max_preview_rows,
            )
        _emit_inspection(report, json_output=json_output, inferred_types=inferred)
    except DataReadyError as exc:
        _fail(exc, json_output=json_output, exit_code=3)
    except Exception:
        _fail_internal(json_output=json_output)


def _threshold_reached(product: object, fail_on: FailOn) -> bool:
    report = product.report  # type: ignore[attr-defined]
    active = [item for item in report.findings if item.status is not FindingStatus.SUPPRESSED]
    if fail_on is FailOn.BLOCKER:
        return any(item.severity is Severity.BLOCKER for item in active)
    if fail_on is FailOn.HIGH:
        return any(item.severity in {Severity.BLOCKER, Severity.HIGH} for item in active)
    return False


@app.command("scan")
def scan_command(
    config_path: Path = typer.Option(..., "--config", "-c", help="项目配置。"),
    output: Optional[Path] = typer.Option(None, "--output", help="覆盖输出根目录。"),
    mode: Optional[ScanMode] = typer.Option(None, "--mode", help="quick 或 standard。"),
    fail_on: FailOn = typer.Option(FailOn.NEVER, "--fail-on"),
    no_charts: bool = typer.Option(False, "--no-charts"),
    evidence: Optional[EvidenceMode] = typer.Option(None, "--evidence"),
    debug: bool = typer.Option(False, "--debug", help="启用脱敏调试提示。"),
    overwrite: bool = typer.Option(False, "--overwrite", help="保留参数兼容；成功 run 永不覆盖。"),
    json_output: bool = typer.Option(False, "--json", help="输出稳定 JSON。"),
) -> None:
    """执行完整扫描并生成唯一、不可覆盖的离线报告包。"""

    try:
        product = scan_project(
            config_path,
            mode=mode,
            output_dir=output,
            evidence_mode=evidence,
            include_charts=not no_charts,
        )
        output_path = render_scan_product(product)
        summary = product.report.run.summary
        assert summary is not None
        payload: dict[str, Any] = {
            "ok": True,
            "run_id": product.report.run.run_id,
            "readiness": summary.readiness.value,
            "output": str(output_path),
            "report_html": str(output_path / "report.html"),
            "counts_by_severity": {
                severity.value: summary.counts_by_severity.get(severity, 0) for severity in Severity
            },
            "warnings": (
                ["--overwrite 不会覆盖成功 run；本次仍生成唯一 run。"] if overwrite else []
            ),
            "debug": debug,
        }
        if json_output:
            typer.echo(_json_text(payload))
        else:
            typer.echo(f"运行：{payload['run_id']}")
            typer.echo(f"结论：{summary.readiness.value.upper()}")
            typer.echo(f"报告：{output_path / 'report.html'}")
            if overwrite:
                typer.echo("说明：成功 run 始终不可覆盖，本次已生成新的唯一目录。")
        if _threshold_reached(product, fail_on):
            raise typer.Exit(code=10)
    except typer.Exit:
        raise
    except DataReadyError as exc:
        _fail(exc, json_output=json_output, exit_code=3)
    except Exception:
        _fail_internal(json_output=json_output, exit_code=4)


@app.command("rescan")
def rescan_command(
    baseline_run: Path = typer.Option(..., "--baseline-run"),
    config_path: Optional[Path] = typer.Option(None, "--config", "-c"),
    train: Optional[Path] = typer.Option(None, "--train"),
    test: Optional[Path] = typer.Option(None, "--test"),
    file_path: Optional[Path] = typer.Option(None, "--file"),
    output: Optional[Path] = typer.Option(None, "--output"),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """对新输入执行扫描并与旧 run 的稳定 finding 指纹比较。"""

    try:
        product = rescan_project(
            baseline_run,
            config_path=config_path,
            file_path=file_path,
            train_path=train,
            test_path=test,
            output_dir=output,
        )
        output_path = render_scan_product(product)
        comparison = product.report.comparison
        assert comparison is not None
        payload: dict[str, Any] = {
            "ok": True,
            "run_id": product.report.run.run_id,
            "output": str(output_path),
            "baseline_readiness": comparison.baseline_readiness.value,
            "candidate_readiness": comparison.candidate_readiness.value,
            "counts_by_status": {
                status.value: count for status, count in comparison.counts_by_status.items()
            },
            "warnings": comparison.warnings,
        }
        if json_output:
            typer.echo(_json_text(payload))
        else:
            typer.echo(
                f"结论变化：{comparison.baseline_readiness.value.upper()} -> "
                f"{comparison.candidate_readiness.value.upper()}"
            )
            typer.echo(
                "变化：" + ", ".join(f"{k}={v}" for k, v in payload["counts_by_status"].items())
            )
            typer.echo(f"比较报告：{output_path / 'comparison.html'}")
    except DataReadyError as exc:
        _fail(exc, json_output=json_output, exit_code=3)
    except Exception:
        _fail_internal(json_output=json_output, exit_code=4)


@rules_app.command("list")
def rules_list(json_output: bool = typer.Option(False, "--json")) -> None:
    """列出全部 68 条 P0 规则。"""

    rules = build_registry().list()
    payload = [
        {
            "rule_id": item.rule_id,
            "name": item.code_name,
            "title": item.title,
            "version": item.version,
            "cost": item.cost.value,
            "default_severity": item.default_severity.value,
            "priority": "P0",
            "scan_modes": sorted(mode.value for mode in item.scan_modes),
        }
        for item in rules
    ]
    if json_output:
        typer.echo(_json_text({"ok": True, "rules": payload}))
        return
    typer.echo("RULE ID       SEVERITY  COST    MODES              NAME")
    for item in payload:
        typer.echo(
            f"{item['rule_id']:<13} {item['default_severity']:<9} "
            f"{item['cost']:<7} {','.join(item['scan_modes']):<18} {item['name']}"
        )


@rules_app.command("show")
def rules_show(
    rule_id: str = typer.Argument(..., help="例如 DR-TG-004。"),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """显示一条规则的版本、目的和适用范围。"""

    try:
        definition = build_registry().get(rule_id.upper())
    except KeyError:
        error = DataReadyError(
            ErrorCode.CONFIG_SCHEMA_INVALID,
            "找不到指定 rule_id。",
            "先运行 `dataready rules list` 查看已发布规则。",
            context={"rule_id": rule_id[:80]},
        )
        _fail(error, json_output=json_output, exit_code=2)
    payload = {
        "rule_id": definition.rule_id,
        "name": definition.code_name,
        "title": definition.title,
        "purpose": "在建模前识别该类数据风险，并提供不破坏原始数据的复检建议。",
        "applicability": {
            "task_types": sorted(item.value for item in definition.task_types),
            "dataset_modes": sorted(item.value for item in definition.dataset_modes),
            "scan_modes": sorted(item.value for item in definition.scan_modes),
        },
        "default_severity": definition.default_severity.value,
        "confidence": definition.confidence.value,
        "cost": definition.cost.value,
        "limitations": "发现由版本化规则和可配置阈值生成，启发式结论需人工确认。",
        "version": definition.version,
    }
    if json_output:
        typer.echo(_json_text({"ok": True, "rule": payload}))
    else:
        for key, value in payload.items():
            typer.echo(f"{key}: {value}")


@report_app.command("render")
def report_render(
    input_path: Path = typer.Option(..., "--input", help="已生成的 report.json。"),
    output_path: Optional[Path] = typer.Option(None, "--output", help="新 HTML 路径。"),
) -> None:
    """从安全的 report.json 重新生成自包含 HTML。"""

    try:
        source = input_path.resolve(strict=True)
        if source.stat().st_size > 100 * 1024 * 1024:
            raise DataReadyError(
                ErrorCode.REPORT_RENDER_FAILED,
                "report.json 超过安全大小限制。",
                "请确认输入来自可信 DataReady run。",
            )
        report = AnalysisReport.model_validate_json(source.read_text(encoding="utf-8"))
        destination = (output_path or source.with_name("report.rendered.html")).resolve(
            strict=False
        )
        if destination.exists():
            raise DataReadyError(
                ErrorCode.OUTPUT_ALREADY_EXISTS,
                "目标 HTML 已存在，默认拒绝覆盖。",
                "请选择新的 --output 路径。",
            )
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("x", encoding="utf-8") as handle:
            handle.write(render_html_report(report))
        typer.echo(f"已生成：{destination}")
    except DataReadyError as exc:
        _fail(exc, json_output=False, exit_code=3)
    except (OSError, UnicodeError, ValidationError):
        error = DataReadyError(
            ErrorCode.REPORT_RENDER_FAILED,
            "无法读取或验证 report.json。",
            "请使用完整、未修改的 DataReady report.json。",
        )
        _fail(error, json_output=False, exit_code=3)
    except Exception:
        _fail_internal(json_output=False)


@app.command("serve")
def serve_command(
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8501, "--port", min=1, max=65535),
    output: Optional[Path] = typer.Option(None, "--output"),
    allow_network: bool = typer.Option(False, "--allow-network"),
) -> None:
    """启动本地 Streamlit 界面。"""

    local_hosts = {"127.0.0.1", "localhost", "::1"}
    if host not in local_hosts and not allow_network:
        error = DataReadyError(
            ErrorCode.OUTPUT_PATH_INVALID,
            "未授权绑定非本机地址。",
            "使用默认 127.0.0.1，或明确理解风险后传入 --allow-network。",
        )
        _fail(error, json_output=False, exit_code=2)
    if host not in local_hosts:
        typer.echo("警告：UI 没有认证，不建议暴露到公网。", err=True)
    ui_path = Path(__file__).parent / "ui" / "app.py"
    environment = os.environ.copy()
    if output is not None:
        environment["DATAREADY_DEFAULT_OUTPUT"] = str(output.resolve(strict=False))
    command = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(ui_path),
        "--server.address",
        host,
        "--server.port",
        str(port),
        "--server.headless",
        "true",
        "--browser.gatherUsageStats",
        "false",
    ]
    try:
        raise_code = subprocess.run(command, check=False, env=environment).returncode
    except OSError:
        _fail_internal(json_output=False)
    raise typer.Exit(code=raise_code)
