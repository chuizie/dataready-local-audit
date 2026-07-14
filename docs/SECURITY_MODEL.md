# 安全与隐私模型

## 威胁

防范损坏/恶意 CSV/XLSX、ZIP/XML 炸弹、路径遍历与替换、输出覆盖输入、Excel 公式注入、HTML
注入、正则拒绝服务、日志/绝对路径/敏感值泄露、临时文件残留、跨会话串数据、运行时遥测和
依赖供应链风险。

## 控制

- 输入：只允许本地常规文件，拒绝 URL/URI/符号链接与扩展名不符；读取前检查大小。
- CSV：有限编码/分隔符检测，低置信需确认，不跳过坏行，检测重复表头和行列上限。
- XLSX：限制条目、解压大小、压缩比和 sheet 数；拒绝宏、加密、外部链接、路径穿越和危险 XML。
- 输出：staging + 文件锁 + 原子发布；已成功 run 永不覆盖；输出不得与输入重合。
- 内容：Jinja autoescape + StrictUndefined；Plotly 本地内联；Excel 公式前缀中和。
- 证据：默认 masked，限制每 finding 数量；敏感候选不回显原值；manifest 不含绝对路径。
- 日志：固定 event 和字段白名单，不接受任意 message 或单元格值。
- 规则：自定义 DSL 无 eval/exec；限制正则长度、危险结构和 allowed_values 数量。
- UI：绑定 127.0.0.1；上传存会话临时目录；不共享 DataFrame cache；后端重复校验。
- 网络：完整扫描与报告在 socket 连接函数被阻断时通过。

## 剩余风险

列名、类别摘要和聚合统计仍可能敏感；遮罩不是匿名化。启发式敏感字段识别可能漏报或误报。
openpyxl/pandas 等解析器仍可能出现未知漏洞，DataReady 不是沙箱。未知来源文件应在隔离环境中
处理，依赖应定期锁定、审计和升级。`raw_local` 会增加本机报告暴露风险。

## 验证命令

```powershell
python -m pytest -q tests/test_security.py tests/test_reporting.py tests/test_no_network_contract.py
python -m scripts.verify_no_network
python -m scripts.verify_synthetic_fixtures
python -m pip_audit
```
