# 性能验收记录

日期：2026-07-13。环境：Windows、本地 SSD、Python 3.13.5；合成宽表，默认 50 万行/100 列限制，
关闭图表以单独衡量扫描与基础报告渲染。峰值内存为进程 PeakWorkingSetSize。

| 场景 | 行数 | 扫描 | 目标 | 报告渲染 | 峰值内存 | 结果 |
|---|---:|---:|---:|---:|---:|---|
| 10 MiB quick | 83,359 | 3.814s | <=15s | 0.273s | 未记录 | PASS |
| 10 MiB standard | 83,359 | 5.116s | <=30s | 0.341s | 240.508 MiB | PASS |
| 50 MiB standard | 416,797 | 15.144s | <=180s | 0.322s | 578.629 MiB | PASS |

命令：`python -m scripts.benchmark_scan --size-mib 50 --mode standard`。结果是本机工程基准，不保证
长字符串、极宽表或较慢磁盘达到相同速度。
