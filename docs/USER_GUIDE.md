# 用户指南

## 1. 准备数据

使用获授权、已脱敏的本地 CSV 或 XLSX 副本。一行应代表同一种业务实体；确认目标列、ID、
group、time 的含义。XLSX 必须指定一个 sheet。保留只读原始版本。

## 2. 创建项目

```powershell
dataready init --dir demo --mode train_test --task classification
```

编辑 `demo/dataready.yaml`：填写 train/test 路径、target；按需设置 ids/groups/time/ignored 和
split.strategy。相对路径从 YAML 目录解析。

## 3. 验证与预检

```powershell
dataready validate-config --config demo/dataready.yaml
dataready inspect --config demo/dataready.yaml
```

`inspect` 不产生 PASS/FAIL。编码低置信时，根据提示显式设置 encoding；不要通过跳过坏行来隐藏
解析问题。

## 4. 扫描

```powershell
dataready scan --config demo/dataready.yaml
dataready scan --config demo/dataready.yaml --mode quick --no-charts
```

quick 适合快速准入；standard 增加漂移、泄漏与统计候选。默认 evidence=masked。不要把
raw_local 报告直接分享。

## 5. 阅读结果

- FAIL：存在未抑制 BLOCKER，或关键规则未成功执行。
- CONDITIONAL_PASS：没有 BLOCKER，但存在 HIGH/MEDIUM 等需确认事项。
- PASS：未发现阻止准入的问题；不等于数据完美或模型一定有效。

先处理关键行动，再查看 finding 的证据、影响、建议和局限。异常值或泄漏候选要结合业务确认。

## 6. 复检

```powershell
dataready rescan --baseline-run demo/output/project/OLD_RUN --config demo/dataready.yaml
```

比较状态为 resolved、new、unchanged、changed、suppressed。配置哈希或规则目录变化时报告会警告，
不能简单把变化全部归因于数据修复。

## 7. 自定义约束

在 `rules.custom_rules` 添加 CU_ 开头的唯一 ID，只能使用白名单 DSL。正则不支持回溯引用、前瞻
等高风险结构；规则违反生成 finding，不自动修改数据。

## 8. 本地界面

运行 `dataready serve` 或 `run_app.bat`，浏览器访问 `http://127.0.0.1:8501`。按六步流程选择输入、
任务与规则；完成后可下载报告包或以本次结果复检。

## 9. 分享与清理

分享前检查列名、类别摘要、遮罩证据和 config snapshot。输出可按组织保留策略删除；输入始终由
用户管理。DataReady 不提供云端备份。
