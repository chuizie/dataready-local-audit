# P0/MUST 需求追踪矩阵

| 需求 | 状态 | 实现 | 验证 |
|---|---|---|---|
| 本地、无 SaaS/遥测/模型依赖 | 完成 | `scan_service.py`、依赖清单 | `test_no_network_contract.py`、verify_no_network |
| classification/regression、single/train_test | 完成 | `models.py`、loaders | 模型、CLI、F01/F09/F14 |
| CSV/XLSX、大小/行列/编码/分隔符 | 完成 | `preflight/`、`ingestion/` | preflight 单元/安全测试、F19 |
| 不修改输入、文件哈希、manifest | 完成 | path policy、hashing、manifest | security/preflight/reporting tests |
| 严格配置、集中阈值、自定义 DSL | 完成 | `models.py`、config loader | model/config/rule tests |
| 68 条 P0 规则与版本目录 | 完成 | `rules/catalog.py`、evaluators | rules tests、F01-F16、RULE_CATALOG |
| deterministic、稳定抽样/fingerprint | 完成 | sampling、canonical、engine | profiling/rules/rescan tests |
| readiness 无综合分数 | 完成 | `rules/readiness.py` | rule/report/fixture tests |
| suppression 与规则失败可见 | 完成 | `rules/engine.py` | engine tests、report Rule_Execution |
| HIGH/BLOCKER 证据/影响/建议/局限 | 完成 | finding builders、template | rules/reporting tests、报告人工检查 |
| 离线 HTML、稳定 JSON、安全 XLSX | 完成 | `reporting/` | reporting tests、F17/F18 |
| summary/config/manifest/log/charts | 完成 | renderer、run_store | reporting integration |
| init/inspect/validate/scan/rules/rescan | 完成 | `cli.py` | CLI e2e tests |
| 六步 Streamlit 本地 UI | 完成 | `ui/app.py` | AppTest/本地健康检查与视觉验收 |
| 复检 comparison 五状态 | 完成 | `rescan_service.py`、comparison | rescan tests、F20 |
| 路径/XML/ZIP/HTML/Excel/正则防护 | 完成 | preflight/security/sanitizers/models | security、report、F17-F19 |
| 日志/报告不泄露原值或绝对路径 | 完成 | safe logging、masking、safe config | logging/reporting tests |
| 临时文件和多会话隔离 | 完成 | TemporaryDirectory、UI session state | service/UI 审阅与 tests |
| 10/50 MiB 性能目标 | 完成 | benchmark_scan.py | 3.814s/5.116s/15.144s 实测 |
| 文档、CI、锁文件、发布清单 | 完成 | 根目录/docs/workflow/uv.lock | 人工审阅与质量门禁 |

规则级追踪见 `docs/RULE_CATALOG.md`，报告字段见 `docs/REPORT_SCHEMA.md`。所有 P0 项均有实现，
没有 TODO/pass 占位。P1（桌面打包、deep、插件规则包）未计入 MVP。
