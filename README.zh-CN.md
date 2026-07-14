# DataReady Local Audit

[English](README.md) | [简体中文](README.zh-CN.md)

DataReady Local Audit 是面向表格型分类和回归项目的本地数据准入工具。它检查本机 CSV/XLSX，
执行版本化规则并生成可复核报告，全程不修改源数据。

## 核心能力

- 支持单数据集和 train/test 两种工作流。
- 检查结构、目标质量、重复、缺失、语义类型、划分完整性、泄漏候选、漂移、可复现性和自定义约束。
- 在 `quick` 或 `standard` 模式下执行 68 条版本化 P0 规则。
- 输出 `PASS`、`CONDITIONAL_PASS` 或 `FAIL`，不使用难以解释的综合质量分数。
- 导出自包含 HTML、稳定 JSON、防公式注入 XLSX、文本摘要、脱敏配置快照和运行清单。
- 通过稳定 finding 指纹复检，标记已解决、新增、未变化、已变化或已抑制的问题。
- 同时提供 Typer CLI 和六步本地 Streamlit 工作台。

## 支持范围

| 项目 | 支持范围 |
|---|---|
| 文件 | 本地 `.csv` 和单工作表 `.xlsx` |
| 任务 | 分类、回归 |
| 数据模式 | 单数据集、train/test 数据集对 |
| 默认限制 | 50 MiB、50 万行、100 列 |
| Python | 3.11-3.13，开发目标为 3.12 |

当前不支持旧版 Excel、宏、加密工作簿、远程 URL、压缩包、数据库、多表连接和非结构化媒体。

## 安装

使用锁文件：

```powershell
python -m pip install uv
uv sync --locked --all-extras
uv run dataready version
```

使用标准虚拟环境：

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

## 快速开始

```powershell
dataready init --dir demo --mode single --task classification
# 编辑 demo/dataready.yaml，填写输入路径、目标列和列角色
dataready validate-config --config demo/dataready.yaml
dataready scan --config demo/dataready.yaml
```

扫描完成后打开 `demo/output/<project_slug>/<run_id>/report.html`。

运行仓库示例：

```powershell
dataready validate-config --config configs/example_single.yaml
dataready scan --config configs/example_single.yaml
```

## CLI

```text
dataready init             创建项目配置
dataready inspect          检查结构和解析，不生成准入结论
dataready validate-config  校验配置、路径、列角色和自定义规则
dataready scan             执行 quick 或 standard 扫描
dataready rules list       查看版本化规则目录
dataready rules show       查看单条规则说明
dataready rescan           将新运行与 baseline 比较
dataready report render    从 report.json 重新生成 HTML
dataready serve            启动本地 Streamlit 工作台
```

`scan --fail-on blocker|high|never` 可用于 CI；`--json` 提供稳定的机器可读输出。

## 本地工作台

```powershell
dataready serve
```

服务默认只绑定 `127.0.0.1`。Windows 用户也可以运行 `run_app.bat`。界面覆盖输入选择、项目上下文、
规则确认、扫描、结果、报告下载和复检。

## 配置

参考 [configs/example_single.yaml](configs/example_single.yaml) 和
[configs/example_train_test.yaml](configs/example_train_test.yaml)。相对输入路径以配置文件目录为基准。

阈值和资源限制集中管理。规则支持禁用、严重程度覆盖、阈值覆盖，以及带原因和可选到期时间的显式
抑制。自定义规则 DSL 支持：

- `required_column`
- `not_null`
- `unique`
- `numeric_range`
- `allowed_values`
- `regex`
- `datetime_range`

DSL 只描述约束，不执行用户代码。

## 报告包

每次成功扫描创建新的不可覆盖运行目录：

```text
output/<project_slug>/<run_id>/
├── report.html
├── report.json
├── findings.xlsx
├── summary.txt
├── config.snapshot.yaml
├── manifest.json
├── logs/run.log
├── charts/
└── assets/
```

报告只保存聚合指标、规则结果、遮罩证据、文件哈希和运行元数据，不保存源文件副本、完整数据行或
绝对输入路径。

## 安全与隐私

- 扫描和报告生成不需要网络连接或遥测。
- 输入文件以只读方式打开，绝不覆盖。
- XLSX 预检会检查异常 ZIP/XML、宏、加密和外部链接。
- HTML 内容会转义；Excel 字符串会进行公式注入防护。
- 日志仅接受固定元数据字段，不记录单元格值。
- UI 上传文件保存在会话隔离的临时目录中。

DataReady 是筛查工具，不是沙箱，也不能替代领域复核。漂移、异常值和泄漏检查输出的是需要解释的
候选风险。处理敏感数据前请阅读 [SECURITY.md](SECURITY.md) 和 [PRIVACY.md](PRIVACY.md)。

## 开发与测试

```powershell
python -m pytest -q
python -m pytest --cov=dataready --cov-report=term-missing
python -m ruff check .
python -m ruff format --check .
python -m mypy src/dataready
python -m scripts.verify_synthetic_fixtures
python -m scripts.verify_no_network
```

确定性的 F01-F20 验收目录覆盖干净数据、目标异常、重复、泄漏、划分重叠、漂移、注入安全、损坏
XLSX 和问题已解决的复检场景。

## 文档

- [用户指南](docs/USER_GUIDE.md)
- [规则目录](docs/RULE_CATALOG.md)
- [报告数据契约](docs/REPORT_SCHEMA.md)
- [安全模型](docs/SECURITY_MODEL.md)
- [性能结果](docs/PERFORMANCE_RESULTS.md)
- [贡献指南](CONTRIBUTING.md)

## 许可证

当前未授予开源许可。详见 [LICENSE_DECISION.md](LICENSE_DECISION.md) 和
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
