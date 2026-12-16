# P4-101 双跳实验交接 · 2026-12-16

本次只跑 CUBIC、DCTCP、HPCC。未启用 PINT 或采样 INT。先看 [结果和主图](README.md)，再看 [测试设计及论文对应](METHODS.md) 与 [离线复核、硬件复测命令](REPRODUCE.md)。

## 当前状态

- 645 个正式编号均已完成，合计 215 组三算法配对，180,345 条流、202,173,269,040 B 交付量。647 次正式尝试中 2 次未通过，均在编号 297。最终验收见 [verification.json](analysis/verification.json)，原始数据见 [七个正式分包](raw/)。
- 第 297 轮对应全互联、WebSearch、seed 55、第二跳限速、HPCC。第一次 H3 记录 237 次非阻塞 DATA 发送错误，[第二次](evidence/hardware/formal2.log) H1 记录 200 次，[第三次](evidence/hardware/formal3.log) 通过。三次三端核对结果均为 300 条流、604,368,160 B，重传分别为 5、378、11 次。每次都沿用原清单与正式程序，只有最后一次满足所有验收条件。统计描述的是通过验收的运行，不能忽略这一负载曾反复触发主机发送阻塞。
- 实测于北京时间 2026-12-16 下午进行。原始日志的 START 字段采用 UTC。交换机和三端计时、诊断进程已结束，退出回执见 [正式回放](evidence/hardware/stop80.log) 和 [独立抓包](evidence/hardware/stop-ce.log)。原控制器重新启动时 PID 为 147857。核验时 `enp4s0f0` 已恢复 DOWN。
- [实验前](evidence/hardware/before.json) 和 [恢复后](evidence/hardware/after.json) 的硬件配置快照相同，[切换日志](evidence/hardware/window.log) 记录了 BASELINE_RESTORED。随后在三台容器分别对另两台执行 `ping -n -c 2 -i 0.2 -W 1 192.168.i.2`。[平台终端回读摘要](evidence/hardware/restored-pings.csv) 记录了 12 个回复，TTL 全为 63。恢复验证针对当次退出时刻，后续团队使用可能改变现场。

## 工作位置

| 位置 | 路径 |
|---|---|
| GitHub | [Humorhunter/P4-final](https://github.com/Humorhunter/P4-final/tree/codex/hpcc-performance/docs/experiments/2026-12-16-paper)，分支 `codex/hpcc-performance` |
| P4-101 共享目录 | `/home/cx-li23/p4-final/docs/experiments/2026-12-16-paper` |
| P4-101 Git 目录 | `/home/hyt24/P4-final/docs/experiments/2026-12-16-paper` |
| 本机 | `p4/results/p4-101-paper-2026-12-16` |
| Host 1、2、3 | 平台分配的 9/0、9/1、9/2。计时程序在 `/root/cc_paper80_1216`，独立 TCP 诊断在 `/root/cc_ce_1216` |

实验占用一台 Tofino，沿用原三台 Host。两个逻辑跳均经过真实硬件出口队列。未使用 P4-106，也没有跨两台物理交换机。设备可能回收，离线复核只依赖本目录。下次运行前重新核对 [平台](https://lab.cs.tsinghua.edu.cn/p4/) 分配、工作区状态和控制器进程，避免沿用旧 PID 或历史会话。常驻单跳程序指向 `hpcc/hpcc_ctrl`，本次双跳代码单独归档。

## 程序入口

| 任务 | 文件 |
|---|---|
| Tofino 解析、回流、CE、两次遥测写入、校验补偿 | [perf630.p4](perf630.p4)、[switch.c](switch.c)、[build.sh](build.sh) |
| 实验切换与恢复、队列配置、BFRT 采样 | [window.py](window.py)、[control.py](control.py)、[cpu_link.py](cpu_link.py) |
| 端点和交换机协调、清单部署 | [agent.py](agent.py)、[link.py](link.py)、[deploy.py](deploy.py)、[bootstrap.py](bootstrap.py) |
| TCP 回放 | [tcp_replay.py](tcp_replay.py) |
| HPCC 控制律、批量收发、接收线程、单测 | [hpcc_630.cpp](hpcc_630.cpp)、[hpcc_fast.cpp](hpcc_fast.cpp)、[receive_queue.cpp](receive_queue.cpp)、[test_paper.cpp](test_paper.cpp) |
| 硬件抓包与计时 | [wire.py](wire.py)、[probe.py](probe.py)、[campaign.py](campaign.py)、[ce_host.py](ce_host.py)、[ce_check.py](ce_check.py) |
| 分包、验收和统计 | [archive.py](archive.py)、[audit.py](audit.py)、[compare.py](compare.py)、[report_stats.py](report_stats.py)、[hop_trace.py](hop_trace.py)、[verify.py](verify.py) |
| 绘图 | [plot.py](plot.py)、[summary_figures.py](summary_figures.py)、[fair_trace.py](fair_trace.py) |

## 每个样本如何追溯

1. 从 [配对表](analysis/matched.csv) 找到场景、分布、seed 或重复号、瓶颈位置对应的三种算法编号。用 [逐轮结果](analysis/rounds.csv) 的 `job` 找到实际成功尝试，编号和尝试号不能混用。
2. [正式归档](raw/) 按编号范围分成七包。解压命令在 [复现说明](REPRODUCE.md)。逐轮流量和队列原始值可直接查询 [流表](analysis/flows.csv.gz) 和 [队列表](analysis/queues.csv.gz)，更底层的硬件读数、主机原始日志及时间戳在压缩包内。
3. 正式测量主机包的 SHA-256 为 `2f233a06fa5c608c42f1e356bee87b0dbac82ff2b5fb66133b40e6020c5545fa`。三端 HPCC 二进制的 SHA-256 均为 `d35612d10de498ac709e32617a1fc5e1d7b971d6356f32bee824e15a411020e8`。见 [主机包](evidence/hardware/host-bundle.z)、[编译及连通记录](evidence/hardware/preflight-1797406054878890218.json) 和 [实际启动日志](evidence/hardware/formal.log)。
4. 交换机共享目录里 `runs/session1/formal/` 是正式数据，`runs/session1/records/` 是预试。**离线解包默认写到本机 `runs/session1/records/`**。不能在共享目录原地执行默认解包命令，使用新目录或 `--records runs/recheck`，并给后续脚本传同一目录。
5. 最早 31 轮预试使用 1200 B 的加性增量。核对论文后改为 80 B，重新编译并从第 1 轮开始实测。原预试封存在 [pilot](evidence/pilot/)，单独用 [pilot.py](pilot.py) 验证。正式统计不含预试、独立抓包、未通过验收的记录或 12 月 15 日的旧版数据。
## 重点检查哪几组数据

- [双长流复核](analysis/fairness-audit.csv) 覆盖编号 121 到 150。每轮的两条流在第 1 至 5 秒内均在传输。把 4 秒分成 40 个 100 ms 小窗，以收端字节插值得到各流速率。每条流小窗速率的均值必须等于同一流 4 秒的总速率，见 [逐窗明细](analysis/fairness-100ms.csv)。
- 第 121 轮是按计划出现的第一轮双长流 HPCC。H1、H2 分别为 90.5、1572.8 Mbps，同期窗口中位数约 2.6、300 kB。40 个小窗里有 33 个出现某一方占比不足 10%。这一轮没有重传和主机 UDP 接收缓冲丢弃。核对 [窗口与速率](figures/first-fairness-trace.png) 可以看到，另一条流完成后，弱流的速率很快上升。不能从这一轮确定差异源于端口、主机线程、反馈定时还是初始竞争。
- [HPCC 回传统计](analysis/feedback.csv) 记录实际 DATA、ACK、有效负载更新及基线重置。对单段流，首个确认可能同时是结束点。评估调窗时，应同时查看 [分大小 FCT](analysis/size.csv) 和 [分流跳间负载比较](analysis/hop-flows.csv.gz)。
- [独立 TCP 标记表](evidence/ce/ce.csv) 只用于核对握手之后的 CE 和 ECE。重算时检查 `sniffer_drops`，且不要把接收端抓到的包数直接当作线上帧数。TCP ACK 可能累计确认多个 DATA，网卡或主机还可能合并小段。
- [失败清单](analysis/failures.csv) 保留没有通过验收的尝试。第 297 轮首次尝试时 H3 日志为 `blocked=242`、`send_errors=237`、`invalid=0`、`failures=0`。152826 个入站 DATA 和发回的 ACK 数一致。[发送代码](hpcc_fast.cpp) 会把暂时无法完成的非阻塞 DATA 调用计为发送错误，单次原因可能是 EAGAIN、ENOBUFS 或 EINTR。未逐次记录 errno。无法据此估计链路丢包。
