# Changelog

## 1.0.0 - 2026-07-13

- 完成 CSV/XLSX 安全预检、确定性加载、语义类型推断、画像和稳定抽样。
- 实现 68 条版本化 P0 规则、quick/standard 模式、阈值覆盖、抑制、规则失败隔离与 readiness。
- 支持 classification/regression、single/train_test、泄漏候选、划分完整性和漂移分析。
- 生成离线 HTML、稳定 JSON、安全 XLSX、摘要、配置快照、manifest 和本地日志。
- 完整提供 init/inspect/validate-config/scan/rules/rescan/report/serve CLI 与六步 Streamlit UI。
- 增加稳定 finding 指纹及 resolved/new/unchanged/changed/suppressed 复检比较。
- 增加 F01-F20 合成验收、运行时网络阻断、注入防护和 1/10/50 MiB 性能脚本。
- 锁定 pytest 9.0.3+ 以修复 PYSEC-2026-1845；最终依赖审计无已知漏洞。

## 0.1.0 - 2026-07-13

- 建立 src 工程、领域模型、配置、预检、CLI 骨架、CI 和安全日志。
