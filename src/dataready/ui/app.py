"""Six-step local Streamlit workflow backed only by application services."""

from __future__ import annotations

import io
import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import streamlit as st
import yaml

from dataready.application import rescan_project, scan_project
from dataready.config import load_project_config
from dataready.models import DatasetRole, EvidenceMode, ScanMode, Severity
from dataready.preflight import inspect_file
from dataready.reporting import render_scan_product
from dataready.rules import build_registry
from dataready.security import sanitize_filename, slugify

PAGES = ("首页", "输入", "任务上下文", "规则确认", "扫描进度", "结果")


def _state() -> None:
    defaults: dict[str, Any] = {
        "page": "首页",
        "workflow": "new",
        "dataset_mode": "single",
        "task_type": "classification",
        "scan_mode": "standard",
        "evidence_mode": "masked",
        "project_name": "DataReady Project",
        "target": "",
        "ids": [],
        "groups": [],
        "ignored": [],
        "time_column": None,
        "split_strategy": "unknown",
        "disabled_rules": [],
        "custom_rules": [],
        "columns": [],
        "input_paths": {},
        "sheet_names": {},
        "encoding": "utf-8",
        "delimiter": ",",
        "include_charts": True,
        "output_dir": os.environ.get("DATAREADY_DEFAULT_OUTPUT", str(Path.cwd() / "output")),
        "existing_config": "",
        "baseline_run": "",
        "preserve_uploads": False,
        "scan_requested": False,
        "scan_complete": False,
        "last_error": None,
        "product": None,
        "run_output": None,
        "config_text": "",
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


def _styles() -> None:
    st.markdown(
        """
        <style>
        :root { --ink:#172126; --line:#d8dfe2; --teal:#247a7a; --amber:#9a6700; --red:#a61b1b; }
        .stApp { color: var(--ink); background: #fff; }
        .block-container { max-width: 1180px; padding-top: 1.6rem; padding-bottom: 4rem; }
        h1, h2, h3, p, label, button { letter-spacing: 0 !important; }
        h1 { font-size: 2rem !important; }
        h2 { font-size: 1.35rem !important; margin-top: 1.4rem !important; }
        [data-testid="stSidebar"] { background: #f4f7f7; border-right: 1px solid var(--line); }
        [data-testid="stMetric"] { border-top: 3px solid #24343b; padding-top: .6rem; }
        [data-testid="stAlert"] { border-radius: 2px; }
        [data-testid="stForm"] { border: 1px solid var(--line); border-radius: 4px; }
        .dr-brand { border-top: 6px solid #24343b; padding-top: 1rem; margin-bottom: 1.2rem; }
        .dr-brand strong { font-size: 1.9rem; }
        .dr-brand span { display:block; color:#5f6d73; }
        .dr-privacy {
          border-left: 5px solid var(--teal); background:#eef7f6;
          padding:.8rem 1rem; margin:1rem 0;
        }
        .dr-fail { color: var(--red); font-weight: 800; }
        .dr-conditional { color: var(--amber); font-weight: 800; }
        .dr-pass { color: #24733b; font-weight: 800; }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _go(page: str) -> None:
    st.session_state.page = page
    st.rerun()


def _temporary_dir() -> Path:
    current = st.session_state.get("temp_dir")
    if current and Path(current).is_dir():
        return Path(current)
    path = Path(tempfile.mkdtemp(prefix="dataready-ui-"))
    st.session_state.temp_dir = str(path)
    return path


def _materialize_upload(upload: Any, role: str) -> Path:
    target = _temporary_dir() / f"{role}-{sanitize_filename(upload.name)}"
    target.write_bytes(upload.getvalue())
    return target


def _format_for(path: Path) -> str:
    return "xlsx" if path.suffix.lower() == ".xlsx" else "csv"


def _dataset_spec(role: str, path: Path) -> dict[str, Any]:
    file_format = _format_for(path)
    spec: dict[str, Any] = {
        "role": role,
        "path": str(path.resolve(strict=True)),
        "format": file_format,
    }
    if file_format == "xlsx":
        spec["sheet_name"] = st.session_state.sheet_names.get(role) or "Sheet1"
    else:
        spec["encoding"] = st.session_state.encoding
        spec["delimiter"] = st.session_state.delimiter
    return spec


def _wizard_payload() -> dict[str, Any]:
    mode = st.session_state.dataset_mode
    paths = st.session_state.input_paths
    datasets = (
        {"primary": _dataset_spec("primary", Path(paths["primary"]))}
        if mode == "single"
        else {
            "train": _dataset_spec("train", Path(paths["train"])),
            "test": _dataset_spec("test", Path(paths["test"])),
        }
    )
    time_column = st.session_state.time_column
    return {
        "schema_version": "1.0",
        "project_name": st.session_state.project_name,
        "project_slug": slugify(st.session_state.project_name),
        "task_type": st.session_state.task_type,
        "dataset_mode": mode,
        "scan_mode": st.session_state.scan_mode,
        "random_seed": 42,
        "evidence_mode": st.session_state.evidence_mode,
        "output_dir": st.session_state.output_dir,
        "datasets": datasets,
        "column_roles": {
            "target": st.session_state.target,
            "ids": st.session_state.ids,
            "groups": st.session_state.groups,
            "time": time_column,
            "ignored": st.session_state.ignored,
            "numeric_overrides": st.session_state.get("numeric_overrides", []),
            "categorical_overrides": st.session_state.get("categorical_overrides", []),
            "datetime_overrides": st.session_state.get("datetime_overrides", []),
        },
        "split": {
            "strategy": st.session_state.split_strategy,
            "expected_entity_disjoint": st.session_state.get("entity_disjoint", False),
            "expected_group_disjoint": st.session_state.get("group_disjoint", False),
            "train_before_test": st.session_state.get("train_before_test", False),
        },
        "rules": {
            "enabled": ["*"],
            "disabled": st.session_state.disabled_rules,
            "custom_rules": st.session_state.custom_rules,
        },
        "report": {"include_charts": st.session_state.include_charts},
    }


def _zip_run(path: Path) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for file_path in sorted(item for item in path.rglob("*") if item.is_file()):
            archive.write(file_path, file_path.relative_to(path))
    return buffer.getvalue()


def _header() -> None:
    st.markdown(
        '<div class="dr-brand"><strong>DataReady</strong>'
        "<span>本地建模前数据准入工作台</span></div>",
        unsafe_allow_html=True,
    )


def _home() -> None:
    _header()
    st.markdown(
        '<div class="dr-privacy">原始数据仅在本机处理；报告不保存完整数据行或绝对输入路径。</div>',
        unsafe_allow_html=True,
    )
    left, middle, right = st.columns(3)
    with left:
        st.subheader("新建检查")
        st.caption("CSV / XLSX，单数据集或 train/test。")
        if st.button("新建", type="primary", icon=":material/add:", use_container_width=True):
            st.session_state.workflow = "new"
            _go("输入")
    with middle:
        st.subheader("打开配置")
        config = st.text_input("dataready.yaml", value=st.session_state.existing_config)
        if st.button("打开", icon=":material/folder_open:", use_container_width=True):
            try:
                loaded = load_project_config(config)
                st.session_state.existing_config = str(loaded.source_path)
                st.session_state.workflow = "existing"
                st.session_state.project_name = loaded.config.project_name
                st.session_state.scan_mode = loaded.config.scan_mode.value
                st.session_state.evidence_mode = loaded.config.evidence_mode.value
                st.session_state.output_dir = str(loaded.config.output_dir)
                _go("规则确认")
            except Exception as exc:
                st.error(f"配置未打开：{type(exc).__name__}")
    with right:
        st.subheader("复检")
        baseline = st.text_input("旧运行目录", value=st.session_state.baseline_run)
        candidate = st.text_input(
            "候选配置", value=st.session_state.existing_config, key="home_candidate"
        )
        if st.button("复检", icon=":material/compare_arrows:", use_container_width=True):
            st.session_state.baseline_run = baseline
            st.session_state.existing_config = candidate
            st.session_state.workflow = "rescan"
            _go("规则确认")


def _input_page() -> None:
    _header()
    st.subheader("输入")
    mode = st.segmented_control(
        "数据模式",
        options=["single", "train_test"],
        default=st.session_state.dataset_mode,
        selection_mode="single",
    )
    st.session_state.dataset_mode = mode or "single"
    source = st.segmented_control(
        "来源",
        options=["本地路径", "上传"],
        default="本地路径",
        selection_mode="single",
    )
    roles = ["primary"] if st.session_state.dataset_mode == "single" else ["train", "test"]
    selected: dict[str, str] = dict(st.session_state.input_paths)
    for role in roles:
        st.markdown(f"**{role}**")
        if source == "上传":
            upload = st.file_uploader(
                f"{role} 文件",
                type=["csv", "xlsx"],
                key=f"upload-{role}",
                label_visibility="collapsed",
            )
            if upload is not None:
                selected[role] = str(_materialize_upload(upload, role))
        else:
            selected[role] = st.text_input(
                f"{role} 路径",
                value=selected.get(role, ""),
                key=f"path-{role}",
            )
        current = selected.get(role, "")
        if current.lower().endswith(".xlsx"):
            st.session_state.sheet_names[role] = st.text_input(
                f"{role} 工作表",
                value=st.session_state.sheet_names.get(role, "Sheet1"),
                key=f"sheet-{role}",
            )
    with st.expander("CSV 高级设置"):
        st.session_state.encoding = st.selectbox("编码", ["utf-8", "utf-8-sig", "gb18030"], index=0)
        st.session_state.delimiter = st.selectbox("分隔符", [",", "\t", ";", "|"])
    st.session_state.preserve_uploads = st.checkbox("扫描后保留本次上传文件", value=False)
    if st.button("预检输入", type="primary", icon=":material/fact_check:"):
        try:
            columns: list[str] = []
            for role in roles:
                path = Path(selected[role]).expanduser().resolve(strict=True)
                report = inspect_file(
                    path,
                    sheet_name=st.session_state.sheet_names.get(role),
                    encoding=(st.session_state.encoding if path.suffix.lower() == ".csv" else None),
                    delimiter=(
                        st.session_state.delimiter if path.suffix.lower() == ".csv" else None
                    ),
                    role=DatasetRole(role),
                )
                item = report.results[0]
                st.success(
                    f"{role}: {item.rows} 行 × {item.columns} 列，SHA-256 {item.sha256[:12]}…"
                )
                if role in {"primary", "train"}:
                    columns = item.column_names
                selected[role] = str(path)
            st.session_state.input_paths = selected
            st.session_state.columns = columns
        except Exception as exc:
            st.error(f"预检失败：{type(exc).__name__}")
    if st.session_state.columns and st.button("继续到任务上下文", icon=":material/arrow_forward:"):
        _go("任务上下文")


def _context_page() -> None:
    _header()
    st.subheader("任务上下文")
    columns = st.session_state.columns
    if not columns:
        st.warning("请先完成输入预检。")
        return
    st.session_state.project_name = st.text_input("项目名", value=st.session_state.project_name)
    task = st.segmented_control(
        "任务类型",
        options=["classification", "regression"],
        default=st.session_state.task_type,
    )
    st.session_state.task_type = task or "classification"
    default_target = (
        columns.index(st.session_state.target) if st.session_state.target in columns else 0
    )
    st.session_state.target = st.selectbox("目标列", columns, index=default_target)
    feature_columns = [column for column in columns if column != st.session_state.target]
    st.session_state.ids = st.multiselect("稳定 ID", feature_columns, default=st.session_state.ids)
    st.session_state.groups = st.multiselect(
        "分组列", feature_columns, default=st.session_state.groups
    )
    time_options = ["无", *feature_columns]
    current_time = st.session_state.time_column or "无"
    st.session_state.time_column = st.selectbox(
        "时间列", time_options, index=time_options.index(current_time)
    )
    if st.session_state.time_column == "无":
        st.session_state.time_column = None
    st.session_state.ignored = st.multiselect(
        "忽略列", feature_columns, default=st.session_state.ignored
    )
    with st.expander("类型覆盖"):
        st.session_state.numeric_overrides = st.multiselect("数值", feature_columns)
        st.session_state.categorical_overrides = st.multiselect("类别", feature_columns)
        st.session_state.datetime_overrides = st.multiselect("日期", feature_columns)
    if st.session_state.dataset_mode == "train_test":
        st.session_state.split_strategy = st.selectbox(
            "划分策略", ["unknown", "random", "stratified", "group", "time"]
        )
        st.session_state.entity_disjoint = st.checkbox("train/test 实体应互斥")
        st.session_state.group_disjoint = st.checkbox("train/test 分组应互斥")
        st.session_state.train_before_test = st.checkbox("训练时间必须早于测试时间")
    if st.button("继续到规则确认", type="primary", icon=":material/arrow_forward:"):
        _go("规则确认")


def _custom_rule_form() -> None:
    with st.expander("添加自定义约束"), st.form("custom-rule"):
        rule_type = st.selectbox(
            "约束类型",
            [
                "required_column",
                "not_null",
                "unique",
                "numeric_range",
                "allowed_values",
                "regex",
                "datetime_range",
            ],
        )
        column = st.selectbox("列", st.session_state.columns or ["column"])
        severity = st.selectbox("严重程度", ["high", "medium", "low"])
        minimum = st.number_input("最小值", value=None, key="custom-min")
        maximum = st.number_input("最大值", value=None, key="custom-max")
        values = st.text_input("允许值（逗号分隔）")
        pattern = st.text_input("安全正则")
        submitted = st.form_submit_button("添加", icon=":material/add:")
        if submitted:
            custom: dict[str, Any] = {
                "id": f"CU_UI_{len(st.session_state.custom_rules) + 1:03d}",
                "type": rule_type,
                "column": column,
                "severity": severity,
                "description": "通过本地 UI 添加的业务约束",
            }
            if rule_type == "numeric_range":
                custom.update({"min": minimum, "max": maximum})
            elif rule_type == "allowed_values":
                custom["values"] = [item.strip() for item in values.split(",") if item.strip()]
            elif rule_type == "regex":
                custom["pattern"] = pattern
            elif rule_type == "datetime_range":
                custom["start"] = "1900-01-01"
            st.session_state.custom_rules.append(custom)


def _rules_page() -> None:
    _header()
    st.subheader("规则确认")
    scan_mode = st.segmented_control(
        "扫描模式",
        options=["quick", "standard"],
        default=st.session_state.scan_mode if st.session_state.scan_mode != "deep" else "standard",
    )
    st.session_state.scan_mode = scan_mode or "standard"
    evidence = st.segmented_control(
        "证据模式",
        options=["none", "masked", "raw_local"],
        default=st.session_state.evidence_mode,
    )
    st.session_state.evidence_mode = evidence or "masked"
    st.session_state.include_charts = st.toggle(
        "生成聚合图表", value=st.session_state.include_charts
    )
    st.session_state.output_dir = st.text_input("输出目录", value=st.session_state.output_dir)
    registry = build_registry().list()
    applicable = [
        item for item in registry if ScanMode(st.session_state.scan_mode) in item.scan_modes
    ]
    st.caption(f"当前模式将考虑 {len(applicable)} / {len(registry)} 条 P0 规则。")
    st.session_state.disabled_rules = st.multiselect(
        "禁用规则",
        [item.rule_id for item in applicable],
        default=[
            item
            for item in st.session_state.disabled_rules
            if item in {r.rule_id for r in applicable}
        ],
    )
    if st.session_state.workflow == "new":
        _custom_rule_form()
        if st.session_state.custom_rules:
            st.dataframe(st.session_state.custom_rules, use_container_width=True, hide_index=True)
    if st.button("开始扫描", type="primary", icon=":material/play_arrow:"):
        st.session_state.scan_requested = True
        st.session_state.scan_complete = False
        _go("扫描进度")


def _cleanup_uploads() -> None:
    temporary = st.session_state.get("temp_dir")
    if not temporary or st.session_state.preserve_uploads:
        return
    path = Path(temporary)
    if path.exists() and path.name.startswith("dataready-ui-"):
        shutil.rmtree(path, ignore_errors=True)
    st.session_state.temp_dir = None


def _scan_page() -> None:
    _header()
    st.subheader("扫描进度")
    if not st.session_state.scan_requested:
        st.info("扫描尚未开始。")
        return
    if st.button("取消本次扫描", icon=":material/cancel:"):
        st.session_state.scan_requested = False
        _go("规则确认")
    progress = st.progress(0, text="准备配置")
    try:
        with st.status("DataReady 正在执行", expanded=True) as status:
            if st.session_state.workflow == "new":
                payload = _wizard_payload()
                config_path = _temporary_dir() / "dataready.yaml"
                config_text = yaml.safe_dump(payload, allow_unicode=True, sort_keys=False)
                config_path.write_text(config_text, encoding="utf-8")
                st.session_state.config_text = config_text
            else:
                config_path = (
                    Path(st.session_state.existing_config).expanduser().resolve(strict=True)
                )
                st.session_state.config_text = config_path.read_text(encoding="utf-8")
            progress.progress(20, text="输入预检与加载")
            st.write("输入预检、哈希和资源限制")
            if st.session_state.workflow == "rescan":
                product = rescan_project(
                    st.session_state.baseline_run,
                    config_path=config_path,
                    output_dir=Path(st.session_state.output_dir),
                )
            else:
                product = scan_project(
                    config_path,
                    mode=ScanMode(st.session_state.scan_mode),
                    output_dir=Path(st.session_state.output_dir),
                    evidence_mode=EvidenceMode(st.session_state.evidence_mode),
                    include_charts=st.session_state.include_charts,
                )
            progress.progress(70, text="规则执行与 readiness")
            st.write("画像、P0 规则和准入结论")
            output = render_scan_product(product)
            progress.progress(100, text="报告已发布")
            st.write("HTML、JSON、XLSX、摘要和运行清单")
            status.update(label="扫描完成", state="complete", expanded=False)
        st.session_state.product = product
        st.session_state.run_output = str(output)
        st.session_state.scan_complete = True
        st.session_state.scan_requested = False
        _cleanup_uploads()
        _go("结果")
    except Exception as exc:
        st.session_state.last_error = type(exc).__name__
        progress.empty()
        st.error(f"扫描失败：{type(exc).__name__}")


def _results_page() -> None:
    _header()
    st.subheader("结果")
    product = st.session_state.product
    output_text = st.session_state.run_output
    if product is None or not output_text:
        st.info("当前会话没有已完成的扫描。")
        return
    output = Path(output_text)
    report = product.report
    summary = report.run.summary
    assert summary is not None
    css_class = {
        "fail": "dr-fail",
        "conditional_pass": "dr-conditional",
        "pass": "dr-pass",
    }[summary.readiness.value]
    st.markdown(
        f'<div class="{css_class}">{summary.readiness.value.upper()}</div>',
        unsafe_allow_html=True,
    )
    columns = st.columns(5)
    severities: list[Severity] = list(Severity)
    for metric, severity in zip(columns, severities, strict=True):
        metric.metric(severity.value.upper(), summary.counts_by_severity.get(severity, 0))
    st.markdown("**关键行动**")
    for action in summary.top_actions[:5]:
        st.write(f"P{action.priority} · {action.action}")
    levels = st.multiselect(
        "筛选严重程度",
        [item.value for item in Severity],
        default=[item.value for item in Severity],
    )
    rows = [
        {
            "严重程度": item.severity.value,
            "规则": item.rule_id,
            "列": ", ".join(item.columns),
            "摘要": item.summary,
            "状态": item.status.value,
        }
        for item in report.findings
        if item.severity.value in levels
    ]
    st.dataframe(rows, use_container_width=True, hide_index=True)
    left, middle, right = st.columns(3)
    with left:
        st.download_button(
            "下载报告包",
            data=_zip_run(output),
            file_name=f"{report.run.run_id}.zip",
            mime="application/zip",
            icon=":material/download:",
            use_container_width=True,
        )
    with middle:
        st.link_button(
            "打开 HTML 报告",
            (output / "report.html").as_uri(),
            icon=":material/open_in_new:",
            use_container_width=True,
        )
    with right:
        st.download_button(
            "保存配置",
            data=st.session_state.config_text,
            file_name="dataready.yaml",
            mime="text/yaml",
            icon=":material/save:",
            use_container_width=True,
        )
    if report.comparison is not None:
        st.markdown("**复检变化**")
        st.json(
            {status.value: count for status, count in report.comparison.counts_by_status.items()}
        )
    if st.button("以本次结果复检", icon=":material/compare_arrows:"):
        st.session_state.baseline_run = str(output)
        st.session_state.workflow = "rescan"
        _go("首页")


def main() -> None:
    st.set_page_config(
        page_title="DataReady",
        page_icon=None,
        layout="wide",
        initial_sidebar_state="expanded",
    )
    _state()
    _styles()
    selected = st.sidebar.radio(
        "检查流程",
        PAGES,
        index=PAGES.index(st.session_state.page),
    )
    st.session_state.page = selected
    st.sidebar.caption("仅本机 · 无外网依赖 · 不修改原始数据")
    {
        "首页": _home,
        "输入": _input_page,
        "任务上下文": _context_page,
        "规则确认": _rules_page,
        "扫描进度": _scan_page,
        "结果": _results_page,
    }[selected]()


if __name__ == "__main__":
    main()
