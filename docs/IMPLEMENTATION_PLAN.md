# DataReady 实施计划

规格版本 1.0，执行日期 2026-07-13。阶段 0-9 均已实现并通过本地门禁。

| 阶段 | 状态 | 交付 | 验收结果 |
|---|---|---|---|
| 0 工程骨架 | 完成 | src layout、CLI、日志、CI、测试、追踪文档 | 安装、help、pytest/ruff/mypy 通过 |
| 1 模型/配置/预检 | 完成 | Pydantic、YAML、哈希、CSV/XLSX、安全路径、错误码 | 输入不变、错误精确、日志无原值 |
| 2 加载/画像/抽样 | 完成 | loader、语义类型、profile、StableSampler、manifest | F01/F07/F16、确定性通过 |
| 3 quick P0 | 完成 | registry、executor、核心规则、自定义规则、readiness | 阈值、抑制、失败隔离通过 |
| 4 train/test/standard | 完成 | schema、重叠、时间、类别、漂移、泄漏、统计候选 | F09-F13 通过 |
| 5 报告包 | 完成 | HTML/JSON/XLSX/summary/config/manifest | 多格式一致，F17/F18 注入通过 |
| 6 CLI | 完成 | init/inspect/validate/scan/rules/rescan/report/serve | CLI e2e 与退出码通过 |
| 7 Streamlit | 完成 | 六步本地工作台、下载、复检 | service-only、会话隔离、本地启动通过 |
| 8 复检 | 完成 | fingerprint、comparison、比较报告 | F20 resolved 通过 |
| 9 发布候选 | 完成 | 安全/离线/性能/文档/发布清单 | F01-F20、网络阻断、50 MiB 通过 |

## 最终门禁

- 合成验收：F01-F20 全部通过；F01/F14 PASS，F20 正确解析 resolved。
- 性能：10 MiB quick 3.814s；10 MiB standard 5.116s；50 MiB standard 15.144s。
- 静态检查：Ruff、Ruff format、mypy strict 通过。
- 测试：105 passed、1 skipped；总体覆盖率 88%。
- 依赖审计：pytest 升级至 9.0.3+ 后，`pip-audit` 未发现已知漏洞。
- 运行时离线：socket connect/create_connection/connect_ex 阻断下完整扫描与渲染通过。

`deep` 仅保留为未来版本枚举，MVP 明确拒绝执行。安装包/单文件桌面打包属于 P1，不阻塞本地
Python 版 1.0.0。
