"""Bounded, aggregate-only Plotly figures for the offline report."""

from __future__ import annotations

from collections import Counter

import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

from dataready.application.models import AnalysisReport
from dataready.models import FindingStatus, Severity

COLORS = {
    "blocker": "#a61b1b",
    "high": "#d9480f",
    "medium": "#b7791f",
    "low": "#247a7a",
    "info": "#52616b",
}


def _fragment(figure: go.Figure) -> str:
    figure.update_layout(
        template="plotly_white",
        margin={"l": 48, "r": 24, "t": 42, "b": 54},
        font={"family": "Segoe UI, Microsoft YaHei, sans-serif", "size": 12},
        paper_bgcolor="white",
        plot_bgcolor="white",
        showlegend=False,
        height=320,
    )
    return str(
        figure.to_html(
            full_html=False,
            include_plotlyjs=False,
            config={"displayModeBar": False, "responsive": True},
        )
    )


def build_charts(report: AnalysisReport) -> tuple[str, dict[str, str]]:
    """Return one inline Plotly runtime and a fixed set of aggregate charts."""

    charts: dict[str, str] = {}
    active = [item for item in report.findings if item.status is not FindingStatus.SUPPRESSED]
    counts = Counter(item.severity.value for item in active)
    severity_order = [severity.value for severity in Severity]
    severity = go.Figure(
        go.Bar(
            x=[counts.get(item, 0) for item in severity_order],
            y=[item.upper() for item in severity_order],
            orientation="h",
            marker_color=[COLORS[item] for item in severity_order],
            text=[counts.get(item, 0) for item in severity_order],
            textposition="outside",
            hovertemplate="%{y}: %{x}<extra></extra>",
        )
    )
    severity.update_layout(title="发现严重程度分布", xaxis_title="发现数量")
    charts["severity"] = _fragment(severity)

    missing_rows: list[tuple[float, str, str]] = []
    type_counts: Counter[str] = Counter()
    duplicate_labels: list[str] = []
    duplicate_values: list[int] = []
    for role, profile in report.profiles.profiles.items():
        duplicate_labels.append(role.value)
        duplicate_values.append(profile.duplicate_rows)
        for column in profile.column_profiles.values():
            missing_rows.append((column.missing_ratio, role.value, column.name))
            type_counts[column.inferred_type.value] += 1
    top_missing = sorted(missing_rows, reverse=True)[:20]
    if top_missing:
        missing = go.Figure(
            go.Bar(
                x=[value for value, _role, _column in top_missing],
                y=[f"{role}: {column}" for _value, role, column in top_missing],
                orientation="h",
                marker_color="#247a7a",
                hovertemplate="%{y}: %{x:.1%}<extra></extra>",
            )
        )
        missing.update_layout(
            title="缺失率 Top 20",
            xaxis={"title": "缺失率", "tickformat": ".0%", "range": [0, 1]},
            yaxis={"autorange": "reversed"},
            height=max(320, len(top_missing) * 26),
        )
        charts["missing"] = _fragment(missing)

    types = go.Figure(
        go.Bar(
            x=list(type_counts),
            y=list(type_counts.values()),
            marker_color="#4f6d7a",
            hovertemplate="%{x}: %{y}<extra></extra>",
        )
    )
    types.update_layout(title="推断语义类型分布", yaxis_title="列数")
    charts["types"] = _fragment(types)

    duplicates = go.Figure(
        go.Bar(
            x=duplicate_labels,
            y=duplicate_values,
            marker_color="#b7791f",
            text=duplicate_values,
            textposition="outside",
            hovertemplate="%{x}: %{y}<extra></extra>",
        )
    )
    duplicates.update_layout(title="额外完全重复行", yaxis_title="行数")
    charts["duplicates"] = _fragment(duplicates)

    drift = [
        item
        for item in active
        if item.rule_id in {"DR-SC-009", "DR-SC-010", "DR-SC-011"}
        and isinstance(item.metric_value, (int, float))
    ]
    drift = sorted(drift, key=lambda item: float(item.metric_value or 0), reverse=True)[:10]
    if drift:
        drift_chart = go.Figure(
            go.Bar(
                x=[float(item.metric_value or 0) for item in drift],
                y=[", ".join(item.columns) for item in drift],
                orientation="h",
                marker_color="#d9480f",
                hovertemplate="%{y}: %{x:.3f}<extra></extra>",
            )
        )
        drift_chart.update_layout(title="分布漂移 Top 10", yaxis={"autorange": "reversed"})
        charts["drift"] = _fragment(drift_chart)

    return get_plotlyjs(), charts
