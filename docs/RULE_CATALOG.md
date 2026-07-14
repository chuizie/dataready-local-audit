# DataReady P0 规则目录

目录版本 `1.0.0`，共 68 条。默认严重程度可由阈值动态升级或由配置显式覆盖；被抑制的 finding
仍保留在报告中。`deep` 仅表示未来适用性，MVP 不执行 deep 扫描。

| Rule ID | 标题 | 默认严重程度 | 扫描模式 | 成本 |
|---|---|---|---|---|
| DR-PF-001 | 不支持的输入格式 | blocker | quick/standard | low |
| DR-PF-002 | 输入文件超过限制 | blocker | quick/standard | low |
| DR-PF-003 | 输入文件为空 | blocker | quick/standard | low |
| DR-PF-004 | 输入文件读取失败 | blocker | quick/standard | low |
| DR-PF-005 | 数据行数超过限制 | blocker | quick/standard | low |
| DR-PF-006 | 数据列数超过限制 | blocker | quick/standard | low |
| DR-ST-001 | 数据集没有数据行 | blocker | quick/standard | low |
| DR-ST-002 | 存在重复列名 | blocker | quick/standard | low |
| DR-ST-003 | 存在空白列名 | high | quick/standard | low |
| DR-ST-004 | 规范化列名冲突 | high | quick/standard | low |
| DR-ST-005 | 数据集样本量很小 | high | quick/standard | low |
| DR-ST-006 | 高维低样本候选 | medium | quick/standard | low |
| DR-ST-007 | XLSX 公式缓存未确认 | high | quick/standard | low |
| DR-TG-001 | 未配置目标列 | blocker | quick/standard | low |
| DR-TG-002 | 目标列不存在 | blocker | quick/standard | low |
| DR-TG-003 | 目标列全部缺失 | blocker | quick/standard | low |
| DR-TG-004 | 目标列部分缺失 | high | quick/standard | low |
| DR-TG-005 | 目标列为常量 | blocker | quick/standard | low |
| DR-TG-006 | 分类目标基数可疑 | high | quick/standard | low |
| DR-TG-007 | 分类目标不平衡 | medium | quick/standard | low |
| DR-TG-008 | 回归目标不是数值 | blocker | quick/standard | low |
| DR-TG-009 | 回归目标含无穷值 | high | quick/standard | low |
| DR-TG-010 | 回归目标极端偏态 | info | quick/standard | low |
| DR-DP-001 | 存在完全重复行 | medium | quick/standard | medium |
| DR-DP-002 | 相同特征对应冲突目标 | high | quick/standard | medium |
| DR-ID-001 | 配置 ID 不唯一 | medium | quick/standard | low |
| DR-ID-002 | 标识符型特征候选 | medium | quick/standard | low |
| DR-ID-003 | 高基数类别特征 | medium | quick/standard | low |
| DR-MS-001 | 全缺失列 | high | quick/standard | low |
| DR-MS-002 | 高缺失列 | low | quick/standard | low |
| DR-MS-003 | 空字符串未视为空值 | medium | quick/standard | low |
| DR-MS-004 | 缺失与目标相关候选 | info | standard | medium |
| DR-VL-001 | 常量特征 | medium | quick/standard | low |
| DR-VL-002 | 近常量特征 | low | quick/standard | low |
| DR-TY-001 | 列中混合语义类型 | medium | quick/standard | low |
| DR-TY-002 | 数值以文本存储 | medium | quick/standard | low |
| DR-TY-003 | 日期以文本存储 | low | quick/standard | low |
| DR-TY-004 | 数值特征含无穷值 | high | quick/standard | low |
| DR-TY-005 | 字符串含首尾空白 | low | quick/standard | low |
| DR-TY-006 | 类别规范化冲突 | medium | quick/standard | low |
| DR-TY-007 | 潜在敏感字段 | medium | quick/standard | low |
| DR-CU-001 | 自定义必需列缺失 | high | quick/standard | low |
| DR-CU-002 | 自定义非空约束违规 | high | quick/standard | low |
| DR-CU-003 | 自定义唯一约束违规 | high | quick/standard | low |
| DR-CU-004 | 自定义数值范围违规 | high | quick/standard | low |
| DR-CU-005 | 自定义允许值违规 | high | quick/standard | low |
| DR-CU-006 | 自定义正则约束违规 | high | quick/standard | low |
| DR-CU-007 | 自定义日期范围违规 | high | quick/standard | low |
| DR-SC-001 | 测试集缺少训练特征 | blocker | quick/standard | low |
| DR-SC-002 | 测试集存在额外列 | medium | quick/standard | low |
| DR-SC-003 | train/test 类型不一致 | high | quick/standard | low |
| DR-SC-004 | train/test 行重叠 | high | quick/standard | medium |
| DR-SC-005 | train/test 实体重叠 | medium | quick/standard | low |
| DR-SC-006 | train/test 组重叠 | blocker | quick/standard | low |
| DR-SC-007 | 时间划分顺序违规 | blocker | quick/standard | low |
| DR-SC-008 | 测试集出现训练未见类别 | medium | standard | medium |
| DR-SC-009 | train/test 缺失率漂移 | medium | standard | medium |
| DR-SC-010 | 数值分布漂移 | medium | standard | high |
| DR-SC-011 | 类别分布漂移 | medium | standard | high |
| DR-LK-001 | 特征等于目标 | blocker | standard | medium |
| DR-LK-002 | 类别特征近乎确定目标 | high | standard | high |
| DR-LK-003 | 特征与回归目标极端相关 | medium | standard | high |
| DR-LK-004 | 特征名含后验语义 | medium | standard | low |
| DR-RP-001 | 缺少稳定记录引用 | low | quick/standard | low |
| DR-RP-002 | 划分策略未知 | medium | quick/standard | low |
| DR-RP-003 | 随机种子未记录 | low | quick/standard | low |
| DR-FT-001 | 高度相关特征对 | medium | standard | high |
| DR-FT-002 | 统计异常值候选 | info | standard | medium |

## 规则契约

每个 finding 包含规则与版本、严重程度、置信度、数据集角色、列、摘要、影响、建议、局限、
指标/阈值、受影响数量/比例、遮罩证据和稳定 fingerprint。异常值与泄漏启发式必须表述为候选。

运行时使用 `dataready rules show DR-SC-010` 查看单条元数据。规则语义变化必须升级 version；纯
文案修订不改变 fingerprint。阈值键来自 `ThresholdConfig`，未知键在配置阶段拒绝。
