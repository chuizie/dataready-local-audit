# ruff: noqa: E501
"""Small self-contained rescan comparison report."""

from __future__ import annotations

from html import escape

from dataready.models import ComparisonReport


def render_comparison_html(comparison: ComparisonReport) -> str:
    rows = []
    for item in comparison.findings:
        finding = item.candidate or item.baseline
        assert finding is not None
        rows.append(
            "<tr>"
            f"<td>{escape(item.status.value)}</td>"
            f"<td>{escape(finding.severity.value.upper())}</td>"
            f"<td>{escape(finding.rule_id)}</td>"
            f"<td>{escape(', '.join(finding.columns) or '-')}</td>"
            f"<td>{escape(finding.summary)}</td>"
            "</tr>"
        )
    counts = "".join(
        f"<li><b>{escape(status.value)}</b><span>{count}</span></li>"
        for status, count in comparison.counts_by_status.items()
    )
    warnings = "".join(f"<li>{escape(item)}</li>" for item in comparison.warnings)
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>DataReady 复检对比</title><style>
body{{margin:0;color:#172126;font:15px/1.6 "Segoe UI","Microsoft YaHei",sans-serif;letter-spacing:0}}
main{{max-width:1100px;margin:auto;padding:44px 24px 64px}}h1{{font-size:34px;margin:0 0 8px}}p{{color:#5f6d73}}
.change{{font-size:22px;font-weight:750;margin:24px 0;padding:18px 0;border-block:1px solid #d8dfe2}}
ul.metrics{{display:grid;grid-template-columns:repeat(5,1fr);list-style:none;padding:0;border:1px solid #d8dfe2}}
.metrics li{{padding:14px;border-right:1px solid #d8dfe2}}.metrics span{{display:block;font-size:24px}}
.table{{overflow:auto;border:1px solid #d8dfe2}}table{{width:100%;min-width:760px;border-collapse:collapse}}
th,td{{padding:10px;text-align:left;vertical-align:top;border-bottom:1px solid #d8dfe2}}th{{background:#24343b;color:white}}
.warning{{border-left:5px solid #9a6700;background:#fff8e6;padding:12px 18px}}code{{overflow-wrap:anywhere}}
@media(max-width:700px){{ul.metrics{{grid-template-columns:repeat(2,1fr)}}}}@media print{{main{{padding:0}}.table{{overflow:visible}}}}
</style></head><body><main><h1>复检对比</h1>
<p>baseline <code>{escape(comparison.baseline_run_id)}</code><br>candidate <code>{escape(comparison.candidate_run_id)}</code></p>
<div class="change">{escape(comparison.baseline_readiness.value.upper())} → {escape(comparison.candidate_readiness.value.upper())}</div>
<ul class="metrics">{counts}</ul>
{f'<div class="warning"><ul>{warnings}</ul></div>' if warnings else ""}
<h2>Finding 变化</h2><div class="table"><table><thead><tr><th>状态</th><th>严重程度</th><th>规则</th><th>列</th><th>摘要</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>
</main></body></html>"""
