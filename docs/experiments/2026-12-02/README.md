# 2026-12-02 真机实验归档

- [结果报告](REPORT.md)、[精确条件](PROTOCOL.md)、[复现与原始记录地址](REPRODUCTION.md)。
- [summary.csv](summary.csv)、[runs.csv](runs.csv)、[flows.csv](flows.csv)：40 配置、200 轮、60,080 条逐流指标。
- [audit.json](audit.json)、[ECN 抓包摘要](probe-evidence.txt)、真实容器终端 `screenshots/`。
- `source/`：执行、分析和整形辅助脚本；`topologies/`：三端配置。
- `workloads/hpcc/`：四份公开 CDF、真实上游链接、固定提交及校验值。
- [被测源码快照](tested-source/README.md)：独立保存，未覆盖顶层算法实现。
- `switch-symmetric.tgz`、`switch-asymmetric.tgz`：硬件原始记录，需解压后分析。
- `h*-verified-results.json.gz`：逐流紧凑指标和原始文件哈希，不是完整 Host 原始日志。
- `h*-raw-archive.txt`：各 Host 上完整归档的路径、大小、SHA-256。
- `final-restored-shaping.log`：恢复回读；`SHA256SUMS`：本目录文件校验清单。

本轮未测 HPCC。物理网络始终是一台 P4-101 的单跳三端连接；复杂化的是通信矩阵与多出口竞争，不是串联多跳。
