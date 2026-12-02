> **2026-12-02 后续更新：** [代码保存说明](docs/CODE_BACKUP_2026-12-02.md)。本文原先记录的四项 cubic 差异已从被测活动版本同步到顶层；原实验快照不变。

# P4-101 详细交接（2026-12-02）

## 1. 当前结论与阅读顺序

已经完成四种公开 CDF、五种场景、CUBIC/DCTCP、五个种子的 **200 轮真机测试：60,000 条 CDF 流＋80 条固定背景流**，三端核验通过。HPCC 目前只有交换机 INT 基础模块，尚未形成主机侧反馈闭环，本轮没有 HPCC 性能结果。

先读 [结果报告](docs/experiments/2026-12-02/REPORT.md)、[条件](docs/experiments/2026-12-02/PROTOCOL.md)、[复现指南](docs/experiments/2026-12-02/REPRODUCTION.md)，再核对 [WORKFLOW.md 第 10 节](WORKFLOW.md) 的两个工作区约定。WORKFLOW 前文 P4-104 是历史记录，本次只用 **P4-101**。本交接记录已完成工作，不代替后续运行/停机/加载的当次授权。

## 2. 线上资源与登录

- [实验平台](https://lab.cs.tsinghua.edu.cn/p4/)
- [指导书](https://lab.cs.tsinghua.edu.cn/router/doc/p4/tofino_lab/)
- [平台操作说明](https://lab.cs.tsinghua.edu.cn/router/doc/p4/tofino_operations/)
- [参考文档云盘](https://cloud.tsinghua.edu.cn/d/9d8a41c81b1c4e46b72e/)
- [GitHub 仓库](https://github.com/Humorhunter/P4-final)

```bash
ssh -i ~/.ssh/id_ed25519_2023030030 -p 20001 cx-li23@166.111.238.181
# 队友使用自己的私钥：
ssh -p 20001 hyt24@166.111.238.181
```

| 用途 | 交换机绝对路径 |
|---|---|
| 共享活动/编译目录，无 .git | `/home/cx-li23/p4-final` |
| 唯一 Git 工作区 | `/home/hyt24/P4-final` |
| 原始实验结果与日志 | `/home/cx-li23/p4-final/results/cdf-2026-12-02/` |
| 完整汇总与离线输入 | `/home/cx-li23/p4-final/results/cdf-2026-12-02/matrix-final/` |
| 本次提交的证据包，两工作区均有 | `<工作区>/docs/experiments/2026-12-02/` |
| 交接入口，两工作区均有 | `<工作区>/HANDOFF.md` |

继续编辑、构建和 Git 操作遵守两个远程工作区约定，不创建第三份工程或本机 clone。Git 以目录所有者 hyt24 执行，root 可使用 `runuser -u hyt24 -- git -C /home/hyt24/P4-final ...`。活动目录修改不会自动进入 Git；同步前检查 diff，不能整目录覆盖未知修改。

本次交换机 tmux 为 `p4final`、pane `p4final:0.0`，用户已提供 root shell。登录后先 `tmux ls`、`tmux list-panes -a` 和 `tmux capture-pane -pt p4final:0.0 -S -40` 核对，不能假设历史 pane 始终存在或空闲。可用 `tmux attach -t p4final` 进入；不要向运行控制器的前台终端发命令或 Ctrl+C。若已无 root 权限，由用户在交互终端完成提权，不把密码放入聊天、脚本、日志或仓库。

## 3. 三端容器与物理拓扑

| Host | 网页终端 | 数据 IP | MAC | 前面板 / dev_port | pipe / pg / queues |
|---|---|---|---|---|---|
| H1 | [Port 1](https://lab.cs.tsinghua.edu.cn/p4/terminal/1/1) | 192.168.1.2/24 | 02:00:00:00:00:01 | 9/0 / 132 | 1 / 1 / 0–7 |
| H2 | [Port 2](https://lab.cs.tsinghua.edu.cn/p4/terminal/1/2) | 192.168.2.2/24 | 02:00:00:00:00:02 | 9/1 / 133 | 1 / 1 / 8–15 |
| H3 | [Port 3](https://lab.cs.tsinghua.edu.cn/p4/terminal/1/3) | 192.168.3.2/24 | 02:00:00:00:00:03 | 9/2 / 134 | 1 / 1 / 16–23 |

Host 使用 eth0，网关是本子网 `.1`。保留平台管理地址和默认路由，仅配置实验地址与明确的对端子网路由。进入后先检查 `ip -br addr`、`ip route`、`ss -lntp`、MAC；表中历史状态不能代替现场。网页容器 root 与交换机 Linux root 不是同一环境，不能混用文件路径。离开网页保留容器，不点删除。

物理连接一直是三个 Host 分别直连一台 P4-101。复杂化通过通信矩阵与各出口独立整形实现：

1. **fanin / W0**：H1/H2→H3，共享 Q3，简单基线。
2. **alltoall / W1**：六个有向对，各 50 条采样流，使用三个出口队列。
3. **hotspot / W2**：0/2/4 秒各开始 100 条新流，热点 H3→H2→H1；80% 热点、20% 均匀背景。
4. **burst / W3-a**：60 条采样流在 0.4 秒指向 H3；另两条 16MiB 背景流从 0.35 秒启动。
5. **asymmetric / W3-b**：沿用 alltoall 同一完整清单，仅改变出口容量。

对称实际出口容量约 2.001562 Gbit/s；不对称为 1.000781/1.500218/2.001562 Gbit/s。这是实验期间状态，最终已恢复关闭整形。没有构造串联多跳，因此不能从这些测试推断多跳 INT 的收益。

## 4. 数据与实现进展

数据为 HPCC 作者仓库公开的 WebSearch、FB Hadoop、AliStorage2019、GoogleRPC2008 **流大小 CDF**，固定提交 `9f4be2a9ead8a90e8bf732c66bd758c00e58e5be`。见 [数据说明](docs/experiments/2026-12-02/workloads/hpcc/README.md) 与 [manifest](docs/experiments/2026-12-02/workloads/hpcc/manifest.json) 的上游真实链接、点数、均值、分位数及 SHA-256。不是原始逐包 trace，到达时刻、通信矩阵和内存载荷由执行器生成。

每场景每数据集用种子 11/22/33/44/55，每轮 300 条 CDF 流；两算法配对共用清单并交替运行顺序。固定背景流独立标识，不计入 CDF FCT 分位数。最终核验收发 ID、地址、长度、内容、实际算法、ECN 状态与计划哈希，全部通过。

- **CUBIC**：Linux TCP 内核实现，监听端口 5500；本轮未协商 ECN。
- **DCTCP**：Linux TCP 内核实现，监听端口 5501。P4 Egress 对 ECT 报文在 `enq_qdepth >= 820 cells` 时标 CE 并更新 checksum；80B/cell 对应 65,600B。容器 `tcp_ecn=2` 只读，但 DCTCP socket 实际能够协商 ECN。抓包有 SEW/S.E/CE/ECE，全部 DCTCP 连接的内核状态验证通过，不再沿用“内核不支持”的旧判断。
- **HPCC**：已有单跳 INT P4/控制器基础，格式见 [HPCC_WIRE_FORMAT.md](docs/HPCC_WIRE_FORMAT.md)。缺少 Host DATA/ACK、遥测回显、论文窗口更新、pacing、恢复及端到端验证；能编译不等于完整 HPCC。
- **代码定位**：活动目录 `scripts/matrix_*.py` 为本轮执行分析脚本；Git 快照在证据包 `source/`，辅助整形脚本与拓扑配置齐全。被测 P4/控制器独立保存到 `tested-source/`，详见该目录 README。此次同步不覆盖 Git 顶层 cubic/hpcc。

## 5. 可以使用的结论与限制

以下为 CUBIC→DCTCP：

- WebSearch 全互联整体 p99 1029.79→522.78ms，五轮均改善；重传 25070→79；≤64KiB 短流 p99 1021.02→12.94ms。
- WebSearch 热点轮换整体 p99 272.74→395.88ms，五轮四轮变差，但短流 p99 30.65→11.02ms、重传 12380→57。负结果保留，不能说所有流都更快。
- FbHdp 不对称整体 p99 115.27→101.41ms，五轮均改善。其他小流分布结果并不统一。

每配置只有五次独立重复，不宣称统计显著。Python 启动滞后 p99 约 2–16ms，小流结果受主机调度影响。FCT 从本地实际建连开始到应用完整回执，使用发送端 monotonic 时钟；不是跨主机单向时延。有限批次 goodput 不是稳态吞吐。

队列约 100ms 采样，峰值是采样下界，不能视为瞬时峰值；watermark 为历史值。硬件 drop counter 延迟刷新，**短轮次窗口的增量不能直接归给该轮算法**。算法对比使用每连接 TCP total_retrans，硬件 drop 仅按整个对称/不对称块交叉验证。

## 6. 证据与原始记录

[证据包](docs/experiments/2026-12-02/README.md) 包含报告、40 配置行、200 轮、60080 条逐流指标、固定计划、紧凑三端记录、完整硬件采集压缩包、真实终端截图、执行与分析源码及 SHA256SUMS。按复现指南解压可离线重算，无需连接硬件。

完整 Host 逐流 JSON、TCP_INFO/TCP_CC_INFO 原始字节、收包日志在每台 Host 的 `/root/p4-final/matrix-2026-12-02/`，分别归档：

| Host | 容器内归档路径 | SHA-256 |
|---|---|---|
| H1 | `/root/p4-final/matrix-evidence-h1-2026-12-02.tgz` | `0162bf96b1d1c497861e8c4a195625106b5b0ec432efb3d3b2d20de8663f4851` |
| H2 | `/root/p4-final/matrix-evidence-h2-2026-12-02.tgz` | `5006c9d757f7a4683015ad4cf0ac8073d134596121ce1ebefacc48eca55e148d` |
| H3 | `/root/p4-final/matrix-evidence-h3-2026-12-02.tgz` | `ee3f01a3f075eb7a6c11a930e7366fd44db52895c22775abc87486672b0dfdc1` |

这是容器内路径，不是交换机 Linux 的 `/root`。Git 中 `h*-verified-results.json.gz` 是紧凑指标及原始文件哈希，不包含上述全部原始字节。旧 12 轮初测与本次 200 轮隔离，不混合分析。

## 7. 最终现场与后续工作

实验结束且同步前核对：ECN `simple_forward` 控制器 `./contrl_test` PID 36697 运行；三个端口整形恢复 `max_rate_enable=false`、rate 10003999 kbps、burst 9216、UPPER，与实验前快照一致。Host 测试/临时汇总服务均停，tcp_ecn=2 未改。未恢复旧无 ECN 程序，也未加载 HPCC。PID 仅为当时记录，接手必须再次核对实时状态。

后续若继续 HPCC，先核对 wire format、队列/时间戳/字节单位及有效整形容量，再补 Host DATA/ACK 回显、论文窗口算法、pacing 和恢复。先用少量流验证序号、字节、窗口、速率与真实遥测，再复用同一批计划比较完整 INT 与稀疏 INT。重点复查全互联短流尾部与热点切换；未形成闭环前不发布 HPCC 性能结论。加载 HPCC 会替换当前流水线，必须先协调停机与恢复，此次同步未执行。

## 8. 接手提示词

> 先读 HANDOFF.md、WORKFLOW.md 第 10 节、docs/experiments/2026-12-02/{REPORT,PROTOCOL,REPRODUCTION}.md 和 docs/HPCC_WIRE_FORMAT.md。只用 P4-101，核对两个远程工作区与三个 Host；先只读检查 Git diff、控制器、地址和整形，不启动第二个控制器，不重跑已完成的 200 轮。四种公开 CDF、五场景、五种子的 CUBIC/DCTCP 已完成，HPCC 只有 INT 基础模块。按本次用户任务继续，保留原始证据与负结果；不要把单跳多出口写成多跳，不把硬件延迟 drop 计数归给短轮次。提权由用户在终端完成，不收集密码。
