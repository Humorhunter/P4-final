# HPCC / TCP CUBIC / DCTCP 硬件性能对比（2026-12-08）

完成了修复后的 **100 轮 HPCC 工作负载测试（30,040 条流全部完成）**，与 2026-12-02 的 100 轮 CUBIC、100 轮 DCTCP 按场景、CDF 和 seed 配对；另外在 12 月 8 日对三种实现各补了 5 轮双长流公平性测试。交付包括代码、原始逐流记录、硬件计数器、分析表、绘图脚本，以及 30 张 PNG 和对应 PDF。

这里的 HPCC 是**真实 Tofino 单跳 INT + 用户态可靠 UDP + HPCC 窗口/pacing 的实验实现**。没有实现完整 RDMA/PFC、硬件 NIC 协议栈、多跳 INT 或 INT 采样扩展。本次交付完成的是此实现的性能测试矩阵，不能称为复现了论文的全部系统与性能。

## 1. 修复内容与验证

原 Python 路径存在发包期间 ACK 处理不足、主机执行开销和完成状态过早释放等问题。修复后采用高效负载生成、持续排空 ACK、校验 ACK 来源/范围、仅对未重传的回显段估计 RTT、完成后保留接收状态。HPCC 更新采用相邻队列样本最小值、按 RTT 平滑利用率、ACK 序号边界控制 reference/stage 更新，停止无反馈时的定时增窗。

性能测试使用新增的 C++17 `hpcc_native.cpp`：每 Host 一个事件循环和 UDP socket，轮询活跃流、每次有界收包、每流窗口及 pacing、选择确认与累计确认、超时重传、完成后 2 秒 ACK linger。固定参数为 RTT=250 μs、eta=0.95、WAI=1200 B、maxstage=5、NIC 上限 10 Gbit/s；DATA 的有效载荷槽固定 1200 B，尾包补零，应用 goodput 只计有效字节。小消息填充与包头开销不计为有效负载。

算法对应作者 `UpdateRateHp` / `FastReactHp` 的单跳适配：[固定版本源码](https://github.com/alibaba-edu/High-Precision-Congestion-Control/blob/9f4be2a9ead8a90e8bf732c66bd758c00e58e5be/simulation/src/point-to-point/model/rdma-hw.cc)。可靠传输和主机调度是本项目实现，不是作者 RDMA 栈。

- Python 单元测试 11 项通过，见 `raw/switch/unit-tests.log`。
- Native 回环：20 条并发流全部完成，无人工丢包时重传为 0；每 23 个 DATA / 19 个 ACK 人工丢一个时仍全部完成。可移植复测记录见 `raw/switch/portable-native-tests.log`，重传次数随调度变化，不作为固定断言。
- 修复后的 GoogleRPC pilot：300/300 完成，重传和 UDP 接收缓冲错误均为 0，最大启动迟到约 0.0168 ms。pilot 未混入正式 100 轮统计。
- 正式矩阵：30,040/30,040 完成，405 个重传 DATA，4 轮累计 343 个主机 UDP `RcvbufErrors`，UDP `InCsumErrors` 增量为 0。不能把这 343 个主机缓冲错误解释为交换机拥塞丢包，不能把重传次数当成唯一丢失包数。

被测 native 源码 SHA-256：`455f3e130e43e0da08662da503532109d490de358020d84e29f6f434db8cd6bb`；Host 二进制 SHA-256：`5286ac16eb1883e37ebad0eab2b10701cb75cbb123d9646f0aaf3c245ebc0a38`。性能数据使用 native，不能据此给 Python 实现宣称相同性能。

## 2. 实验条件与配对

只使用 P4-101 和三个 Host：H1/H2/H3 分别连接 9/0、9/1、9/2（device port 132/133/134），数据地址为 `192.168.1.2`、`192.168.2.2`、`192.168.3.2`。复杂场景改变三端通信矩阵、汇聚/突发和出口容量，**仍是一台交换机，不是多交换机多跳拓扑**。

| 维度 | 条件 |
|---|---|
| CDF | WebSearch、FbHdp、AliStorage2019、GoogleRPC2008 |
| 场景 | fanin、alltoall、hotspot、burst、asymmetric |
| seed | 11、22、33、44、55 |
| 每轮流数 | 300 条 CDF 流；burst 另加两条 16 MiB 固定背景流 |
| 对称容量 | 三个出口实际均为 2,001,562 kbit/s |
| 非对称容量 | 132/133/134 分别为 1,000,781 / 1,500,218 / 2,001,562 kbit/s |
| INT 容量字段 | 按回读 shaping rate 转成 B/s：对称 250,195,250；非对称 125,097,625 / 187,527,250 / 250,195,250 |
| ECN 标记阈值 | TCP pipeline 为 820 cells；每 cell 80 B，即 65,600 B |
| 队列观测 | BFRT 约 100 ms 采样，各出口 8 条队列求和 |

流数据来自 [HPCC 作者公开 CDF](https://github.com/alibaba-edu/High-Precision-Congestion-Control/tree/9f4be2a9ead8a90e8bf732c66bd758c00e58e5be/traffic_gen)。它们是流大小分布，由项目生成合成 workload；不是公开 pcap 或原始业务 trace。复用了 12 月 2 日清单，不重新抽样。`manifest_audit.csv` 与 `code/native-inputs.tgz` 记录并校验每条流的 ID、源宿、大小、计划时间。native ID 比旧清单 ID 多 1。

CUBIC/DCTCP 矩阵来自 12 月 2 日，HPCC 来自 12 月 8 日；虽然清单、设备和 shaping 配对，环境日期和主机运行时仍不同。新的公平性测试三种算法均在 12 月 8 日完成。DCTCP 公平性运行还检查了 `TCP_CC_INFO` 的 enabled 字段。

## 3. 结果

### 3.1 FCT 分位数

每张图含 4 个 CDF × 5 个场景，每种算法显示 5 个 seed；灰线连接相同 seed，黑横线是五轮中位数。FCT 的 p50/p95/p99 均先在每轮 300 条 CDF 流内计算，固定背景流不混入分位数。全部流均成功，无超时样本剔除。

![FCT p99](figures/fct_p99.png)

另见 [p50](figures/fct_p50.png)、[p95](figures/fct_p95.png)。结果并非 HPCC 全面领先。例如 WebSearch/alltoall 的五轮 p99 中位数为 CUBIC 1017.49 ms、DCTCP 478.79 ms、HPCC 1331.77 ms，HPCC 在该条件下更差；AliStorage2019 的多个场景则更低。GoogleRPC 短消息有明显系统级 FCT 差异，但 TCP 的连接建立、Python 线程调度及应用确认与 native UDP 无握手实现不同，大量小流在第一轮 INT 调整前就已发完，不能把差异单独归因于 HPCC 控制算法。

### 3.2 有效吞吐与端口吞吐

![批次有效吞吐](figures/batch_goodput.png)

`goodput_mbps` 是全部有效字节（包括固定背景流）除以首条流实际开始至末条流完成的批次跨度。它受到达过程和尾部 drain 影响，不等于稳态链路利用率。另见 [端口 TX throughput](figures/port_throughput.png)：对每个端口取包围实验起止时刻的 BFRT 累计字节计数差，再除以实际计数窗口；三个端口结果求和。窗口约有 100 ms 的前后扩展，小 RPC 批次的偏差尤其大。端口字节包含协议开销，不能与应用 payload 字节混用。

### 3.3 队列与重传

![WebSearch seed 11 队列](figures/queues_WebSearch_seed11.png)

20 张 `queues_<CDF>_seed<seed>.png` 展示所有组合的三出口时序，使用各轮起点对齐，不按跨主机时间差估计延迟。采样值显示 CUBIC 在部分组合中有持续较高排队，HPCC/DCTCP 的采样队列较低；但约 100 ms 的采样无法捕捉微秒级突发，零样本不等于从未排队，采样最大值只是实际峰值的下界。

![重传](figures/retransmissions.png)

TCP 使用内核 segment retransmission 计数，HPCC 使用可靠 UDP DATA 重传计数，二者分段大小与恢复机制不同。另见 [主机观测限制](figures/hpcc_measurement_quality.png)、[启动迟到](figures/launch_delay.png)：HPCC 最大实际启动迟到为 10.843 ms，最大每轮迟到 p99 为 1.428 ms。保留主机缓冲错误及调度延迟，避免把主机瓶颈写成网络反馈效果。

### 3.4 双长流公平性

H1/H2 各向 H3 发送 1 GiB，三算法各 5 次。以同一个 H3 接收时钟约第 1–5 秒的公共窗口测两条流，两条流在窗口内均未结束。Jain 指数为 `(r1+r2)^2 / (2*(r1^2+r2^2))`。seed 在这里仅是重复轮次标签，工作量固定。

| 算法 | 有效吞吐中位数（Mbit/s） | Jain 中位数 | 每轮重传中位数 |
|---|---:|---:|---:|
| TCP CUBIC | 1884.30 | 0.97820 | 173 |
| TCP DCTCP | 1618.89 | 0.99832 | 0 |
| HPCC | 1674.99 | 0.99959 | 0 |

![长流结果](figures/fairness_and_steady_goodput.png)

![两条流时序](figures/fairness_timeseries.png)

本配置下 HPCC/DCTCP 更均衡，CUBIC 总有效吞吐更高。不能从两条流扩展到任意流数的公平性结论。时序图按约 100 ms 显示，计算使用 native 原始 10 ms、TCP 原始 20 ms 接收采样，窗口端点精确记录在 `fairness.csv`。

## 4. 数据文件与复现

| 文件 | 内容 |
|---|---|
| `runs.csv` | 三算法共 300 行逐轮统计，时间/字节/分位数/重传/主机错误 |
| `paired_metrics.csv` | 相同场景/CDF/seed 的指标及 HPCC 比值；分母为零时比值留空 |
| `fairness.csv` | 15 次双长流结果、公共接收窗口及每流速率 |
| `port_throughput.csv` | 每轮每端口计数窗口与边界余量 |
| `queue_port_series.csv.gz` | 带 block 标识的硬件队列、TX bytes、drop counter |
| `raw/all-flow-raw.json.xz` | 三 Host 原始逐流 CSV 的无损字段导出、运行 meta、TCP 信息、长流原始接收采样 |
| `raw/performance-summary.json` | 从三端记录审计产生的逐轮指标、106 项完整性审计及显示时序 |
| `raw/historical/` | 12 月 2 日 runs/flows CSV、对称与非对称 BFRT 原始序列 |
| `raw/switch/` | 本次硬件配置/恢复回读、采集序列和测试日志；Git 中只纳入必要证据 |
| `code/native-inputs.tgz` | 不可变 workload TSV、index、当时执行器及协调脚本 |
| `plot_performance.py` | 配对清单校验及全部绘图 |
| `audit_raw.py` | 离线重算逐流完成性、FCT/重传、goodput、主机错误与长流公平性 |
| `code/summarize_native.py` | 当时在 Host 1 在线汇总三端记录的脚本 |

离线复现（不接触交换机）：

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python audit_raw.py
.venv/bin/python plot_performance.py
```

`all-flow-raw.json.xz` SHA-256：`957f90029b8385e9ba298cf9455f1b925bf799646760e5dffbfe3d3c997f7b20`。各 Host 位于顶层键 `1/2/3`；`runs.<name>.flows` 保留 CSV 的字符串字段，`meta` 保留二进制 SHA、epoch、退出码、UDP 计数前后值。接收端行没有发送 FCT，`started/fct_ms=-1` 为不适用；不能纳入发送端分位数。`series` 为公平性原始接收采样，`tcp` 为内核和应用结果。

完整逐毫秒 control trace 仍在 Host 的 `/root/complete-h1.tar.gz`、`complete-h2.tar.gz`、`complete-h3.tar.gz`；H1 另有合并包 `/root/HPCC-performance-all-hosts-20261208.tar`，SHA-256 `1d4ad92fe20e749db833f9929c8df38ac9498a53f276ad4748de084fe5dff9d8`。这些完整 trace 包未下载到本地/Git；**本地/Git 已有全部逐流结果、运行元数据及计算本报告所需的接收时序和硬件计数序列**，不依赖在线服务才能重画本报告。

## 5. 复跑及交接

源代码在仓库 `hpcc/host/`。先阅读根目录 WORKFLOW 第 10 节，再确认当前设备归属及控制器，勿直接启动第二个 switchd。Native 构建/回归：

```bash
g++ -O3 -std=c++17 -Wall -Wextra hpcc/host/hpcc_native.cpp -o hpcc_native
python3 hpcc/host/test_hpcc_native.py
(cd hpcc/host && python3 -m unittest test_hpcc_host -v)
```

在三个 Host 分别准备独立运行目录，解包 `code/native-inputs.tgz`，将 `hpcc_native` 与 `matrix_native.py`、`plans/`、`index.json` 放在同一目录。每端以本端数据地址启动 `python3 -m http.server 18080 --bind 192.168.N.2` 供协调；H2/H3 运行 `python3 matrix_native.py N worker`，H1 运行 `python3 matrix_native.py 1 campaign --group pilot`。成功后再执行 `symmetric`；切换为已核验的非对称硬件配置与 INT 容量后执行 `asymmetric`。已有 `runs/<name>` 时脚本拒绝覆盖。HPCC 公平性清单单独保存在 `code/fair-hpcc-*.tsv`：复制到 `plans/`，在 `index.json` 添加 `fairness` 数组（五个文件的无扩展名），随后在 H1 执行 `python3 matrix_native.py 1 campaign --group fairness`。TCP 公平性需要切换回 ECN pipeline 并恢复相同的对称 shaping；在 H2/H3 启动 `python3 fair_tcp.py N worker`，H1 启动 `python3 fair_tcp.py 1 campaign`，各 Host 需维持上述 HTTP 协调服务。不要照搬本报告的历史 epoch、PID 或端口占用状态。

Switch 活动目录 `/home/cx-li23/p4-final`，Git 目录 `/home/hyt24/P4-final`，本轮分支 `codex/hpcc-performance`。本次结束时已恢复 `hpcc_int`，三出口 shaping 关闭、原 max_rate=10003999 kbit/s、burst=9216 B；显式 INT capacity 表项已清空，回到默认 10 Gbit/s。证据 `raw/switch/final-restored.json`。三 Host 的实验执行器和临时 HTTP 服务均已退出。后续应重新实时检查，历史状态不代表当前状态。
