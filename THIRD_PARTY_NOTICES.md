# 第三方依赖说明

DataReady 使用以下主要 Python 包：pandas、numpy、scipy、pydantic、PyYAML、Typer、Rich、
Streamlit、Jinja2、Plotly、openpyxl、defusedxml、charset-normalizer、platformdirs、filelock 和
packaging。测试工具包括 pytest、Hypothesis、Ruff、mypy、pre-commit、jsonschema 与 pip-audit。

各依赖仍受其自身许可证约束；本文件不替代随安装包分发的许可证元数据。发布或重新分发前，
应运行 `python -m pip_audit`，从锁文件生成完整 SBOM/许可证清单并由项目所有者复核。项目未
复制这些依赖的大段源码。
