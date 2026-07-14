"""Secure multi-format report rendering and immutable publication."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml
from jinja2 import Environment, PackageLoader, StrictUndefined, select_autoescape

from dataready.application.models import AnalysisReport, ScanProduct
from dataready.errors import DataReadyError, ErrorCode
from dataready.hashing import sha256_file
from dataready.models import FindingStatus, Severity
from dataready.reporting.charts import build_charts
from dataready.reporting.comparison import render_comparison_html
from dataready.reporting.xlsx_writer import write_findings_workbook
from dataready.storage import OutputTransaction
from dataready.storage.manifest import DEFAULT_CONFIG_VERSION, RULE_CATALOG_VERSION


def _environment() -> Environment:
    return Environment(
        loader=PackageLoader("dataready", "reporting/templates"),
        autoescape=select_autoescape(("html", "xml", "j2"), default=True),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )


def _safe_config_snapshot(product: ScanProduct) -> dict[str, Any]:
    payload = product.effective_config.model_dump(mode="json", by_alias=True)
    datasets = payload["datasets"]
    for key in ("primary", "train", "test"):
        spec = datasets.get(key)
        if spec is not None:
            spec["path"] = Path(spec["path"]).name
    payload["output_dir"] = Path(payload["output_dir"]).name or "output"
    return payload


def _summary_text(report: AnalysisReport) -> str:
    summary = report.run.summary
    assert summary is not None
    lines = [
        f"项目：{report.run.project_name}",
        f"运行：{report.run.run_id}",
        f"准入结论：{summary.readiness.value.upper()}",
        "",
        "发现计数：",
    ]
    for severity in Severity:
        lines.append(f"- {severity.value.upper()}: {summary.counts_by_severity.get(severity, 0)}")
    lines.extend(
        [
            f"- 总计: {summary.total_findings}",
            (
                f"- 规则: 已执行 {summary.executed_rules} / 跳过 {summary.skipped_rules} "
                f"/ 失败 {summary.failed_rules}"
            ),
            "",
            "前 10 个问题：",
        ]
    )
    active = [item for item in report.findings if item.status is not FindingStatus.SUPPRESSED]
    rank = {severity: index for index, severity in enumerate(Severity)}
    for finding in sorted(active, key=lambda value: (rank[value.severity], value.rule_id))[:10]:
        lines.append(f"- [{finding.severity.value.upper()}] {finding.rule_id} {finding.summary}")
    if not active:
        lines.append("- 无未抑制发现")
    lines.extend(["", "前 5 个行动："])
    for action in summary.top_actions[:5]:
        lines.append(f"- P{action.priority} {action.action}")
    if not summary.top_actions:
        lines.append("- 当前无需阻断性修复；按项目流程完成人工复核。")
    lines.extend(["", "运行限制："])
    for limitation in summary.limitations:
        lines.append(f"- {limitation}")
    if not summary.limitations:
        lines.append("- 未记录额外运行限制。")
    lines.append("")
    lines.append("声明：本报告不保证数据完全正确，启发式发现需人工确认。")
    return "\n".join(lines[:200]) + "\n"


def _html(report: AnalysisReport) -> str:
    summary = report.run.summary
    assert summary is not None
    plotly_js, charts = (
        build_charts(report) if report.effective_config.report.include_charts else ("", {})
    )
    active = [item for item in report.findings if item.status is not FindingStatus.SUPPRESSED]
    suppressed = [item for item in report.findings if item.status is FindingStatus.SUPPRESSED]
    rank = {severity: index for index, severity in enumerate(Severity)}
    ordered = sorted(active, key=lambda item: (rank[item.severity], item.rule_id, item.fingerprint))
    failed = [item for item in report.run.rule_manifest if item.status.value == "failed"]
    template = _environment().get_template("report.html.j2")
    return template.render(
        report=report,
        summary=summary,
        active_findings=ordered,
        suppressed_findings=suppressed,
        failed_rules=failed,
        blocker_suppressed=any(item.severity is Severity.BLOCKER for item in suppressed),
        plotly_js=plotly_js,
        charts=charts,
    )


def render_html_report(report: AnalysisReport) -> str:
    """Render a validated report model to one offline HTML document."""

    return _html(report)


def render_scan_product(product: ScanProduct) -> Path:
    """Render all required artifacts and atomically publish the run directory."""

    report = product.report
    config = product.effective_config
    project_slug = report.effective_config.project_slug
    transaction = OutputTransaction(
        output_dir=config.output_dir,
        base_dir=product.config_path.parent,
        project_slug=project_slug,
        run_id=report.run.run_id,
        input_paths=product.input_paths,
    )
    with transaction as paths:
        try:
            (paths.staging_path / "report.json").write_text(
                report.model_dump_json(indent=2, by_alias=True), encoding="utf-8"
            )
            (paths.staging_path / "report.html").write_text(_html(report), encoding="utf-8")
            (paths.staging_path / "summary.txt").write_text(_summary_text(report), encoding="utf-8")
            (paths.staging_path / "config.snapshot.yaml").write_text(
                yaml.safe_dump(
                    _safe_config_snapshot(product),
                    allow_unicode=True,
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
            write_findings_workbook(
                paths.staging_path / "findings.xlsx",
                report,
                config,
            )
            if report.comparison is not None:
                (paths.staging_path / "comparison.json").write_text(
                    report.comparison.model_dump_json(indent=2),
                    encoding="utf-8",
                )
                (paths.staging_path / "comparison.html").write_text(
                    render_comparison_html(report.comparison),
                    encoding="utf-8",
                )
            readiness = report.run.summary.readiness.value if report.run.summary else "unknown"
            (paths.staging_path / "logs" / "run.log").write_text(
                "\n".join(
                    (
                        f"run_id={report.run.run_id}",
                        f"status={report.run.status.value}",
                        f"readiness={readiness}",
                        f"rules={len(report.run.rule_manifest)}",
                        "raw_values_logged=false",
                    )
                )
                + "\n",
                encoding="utf-8",
            )
            generated = {}
            for relative in (
                "report.html",
                "report.json",
                "findings.xlsx",
                "summary.txt",
                "config.snapshot.yaml",
                "logs/run.log",
            ):
                generated[relative] = sha256_file(paths.staging_path / relative)
            if report.comparison is not None:
                for relative in ("comparison.json", "comparison.html"):
                    generated[relative] = sha256_file(paths.staging_path / relative)
            manifest = {
                "schema_version": report.schema_version,
                "run": report.run.model_dump(mode="json", by_alias=True),
                "default_config_version": DEFAULT_CONFIG_VERSION,
                "rule_catalog_version": RULE_CATALOG_VERSION,
                "generated_files_sha256": generated,
                "security": {
                    "absolute_input_paths_saved": False,
                    "raw_rows_saved": False,
                    "network_required": False,
                },
            }
            (paths.staging_path / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2),
                encoding="utf-8",
            )
        except DataReadyError:
            raise
        except Exception as exc:
            raise DataReadyError(
                ErrorCode.REPORT_RENDER_FAILED,
                "生成报告文件失败。",
                "请检查输出空间和本地依赖后重新运行。",
                cause_type=type(exc).__name__,
            ) from exc
        return transaction.commit()
