> **清理前代码已保存：** 见 [代码同步说明](docs/CODE_BACKUP_2026-12-02.md)。已验证的 ECN/P4-101 配置和实验工具现位于仓库顶层。

> **2026-12-02 最新交接：** [HANDOFF.md](HANDOFF.md)。P4-101 的 [200 轮报告和证据](docs/experiments/2026-12-02/README.md) 已归档；HPCC 尚无主机闭环。旧平台描述按最新交接与 WORKFLOW 第 10 节区分。

# P4 Final Project

This repository is the project root. Project components live in subdirectories.

## Components

- `cubic/`: Linux TCP CUBIC baseline and the P4 forwarding/control-plane starter snapshot.

The initial P4 source snapshot was copied from the existing `p4-coding-template` working tree. Its original Git repository and files were left untouched; generated binaries and logs were not copied.

## Network note

The port terminals currently expose `192.168.104.x` addresses. Treat these as terminal/container addresses until packet captures and P4 port counters prove that test traffic traverses the allocated switch ports.
