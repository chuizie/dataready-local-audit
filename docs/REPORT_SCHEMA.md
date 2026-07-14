# 报告数据契约

`report.json` 顶层 schema_version 为 `1.0`，由 `AnalysisReport` Pydantic 模型生成并严格校验。

| 字段 | 类型 | 说明 |
|---|---|---|
| schema_version | string | 报告 schema 版本 |
| rule_catalog_version | string | 规则目录版本 |
| run | object | run_id、UTC 时间、状态、版本、环境、config hash、输入/规则 manifest、summary |
| effective_config | object | 不含绝对路径和原始配置值的有效配置摘要 |
| inspection | object | 文件名、哈希、格式、行列、编码/分隔符、XLSX 结构警告 |
| profiles | object | 数据集与列的聚合画像、语义类型、抽样说明 |
| findings | array | 版本化 finding 列表 |
| comparison | object/null | 复检时的新旧 readiness、计数、五状态和警告 |

## Finding

核心字段包括 `finding_id`、`fingerprint`、`rule_id`、`rule_version`、`dataset_roles`、`columns`、
`severity`、`confidence`、`status`、`summary`、`impact`、`recommendation`、`limitation`、指标、
阈值、受影响数量/比例、`evidence`、确认要求、自动修复能力与 UTC 创建时间。fingerprint 是
64 位小写 SHA-256，finding_id 是每次运行 UUID，复检以 fingerprint 匹配。

## Run Summary

`readiness` 只允许 `pass`、`conditional_pass`、`fail`；同时记录各 severity 数量、finding 总数、
执行/跳过/失败规则数、优先行动、数据集摘要和局限。报告不含百分制综合质量分数。

## Comparison

`status` 只允许 `resolved`、`unchanged`、`new`、`changed`、`suppressed`。比较报告保存 baseline 与
candidate run_id/readiness、状态计数、逐 finding 对照，以及配置或规则目录变化警告。

## 多格式一致性

HTML、XLSX 和 summary 都从同一个已验证的 `AnalysisReport` 渲染，不在模板中重新做业务判断。
XLSX 包含 Summary、Findings、Actions、Rule_Execution、Dataset_Profiles、Suppressions；复检增加
Comparison。所有用户字符串在 HTML autoescape，Excel 中以 `= + - @` 开头的值加单引号。
