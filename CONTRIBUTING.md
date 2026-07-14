# 贡献指南

1. 使用 Python 3.12 和 `uv sync --locked --all-extras` 创建锁定环境。
2. 修改规则语义时升级 rule version，更新 RULE_CATALOG、CHANGELOG、合成预期与 golden 结果。
3. 不提交真实个人数据、输出报告、缓存、绝对路径、令牌或未遮罩值。
4. 业务逻辑放在 `src/dataready`；CLI/UI 只调用 application service。
5. 提交前运行 pytest、ruff、mypy、F01-F20 和网络阻断脚本。

代码使用 src layout、Pydantic v2 严格模型、结构化错误和集中阈值。不得以 TODO、`pass`、静默
异常或随机结果代替 P0 实现；不得自动修改用户输入。
