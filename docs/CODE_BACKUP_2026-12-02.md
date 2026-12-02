# P4-101 清理前代码保存（2026-12-02）

本次将活动目录中已使用的代码落实到仓库顶层，避免只有实验快照而无法直接继续开发。

- `cubic/switch/`：出口队列深度达到 820 cells 后对 ECT 标 CE，并更新 IPv4 checksum。
- `cubic/ctrl/switch_config.h`：P4-101 三端实际 MAC；三端路由保留。
- `scripts/`、`tests/`：已有拓扑、整形、收发、CDF/矩阵实验、分析和失败路径测试。
- `topologies/three-host.json` 与 `workloads/hpcc/`：三端配置和四份原始公开 CDF，来源、固定提交与哈希随附。
- `hpcc/` 已在 Git 中，当前与活动目录相同；仍没有主机 HPCC 闭环。本次未实现新算法。

四个 cubic 改动文件与先前提交的 `docs/experiments/2026-12-02/tested-source/cubic/` 对应快照逐字节一致。原始结果与快照保持不动；本次不重编译、不加载程序、不发实验流量。

历史 `HANDOFF.md` 中“顶层源码未合并”的描述针对 d1097cb 及以前；本次提交后，以上四项已合并。拓扑初版说明涉及较早的 iperf/突发测试，最新 200 轮仍以 `docs/experiments/2026-12-02/` 为准。

本地完整备份位于用户工作区 `p4/backups/p4-101-2026-12-02/`，内容和未完成项以该目录 `BACKUP_README.md` 为准。Git 不包含新运行日志、pcap、二进制或整个 SDE；这些保存在本地归档。已有旧证据提交不删除。
