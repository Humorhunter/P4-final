# ECN 接收事件与 ECN / INT 队列时序采集、绘图指南

## 目标与当前数据边界

本指南给出一条可以复现的路径：在 DCTCP 接收端捕获带 CE 标记的数据包，按捕获时间统计实际到达的 CE 事件；并用交换机队列采样绘制队列随时间变化图。它还说明如何使用 HPCC 的 ACK-carried INT control trace，以及为什么不能把它误称为交换机时间戳或真实端口队列序列。

当前已知材料：

- `results/cdf-2026-12-02/matrix-final/flows.csv` 有 `launch_epoch`、算法、场景、seed、`ecn`、`delivered_ce` 等逐流汇总。`delivered_ce` 是每条流累计的 CE ACK 数，不含每个 CE 包的接收时间；不能据此还原真实逐包 ECN 接收曲线。
- `docs/experiments/2026-12-02/probe-evidence.txt` 保存过 CE/ECE 包样例和抓包统计，但原始 `probe-ecn.pcap` 当前不在两个工作区。样例只能证明曾观察到 CE/ECE，不能作为完整时间序列。
- ECN 硬件队列采样在活动工作区 `results/cdf-2026-12-02/matrix-final/matrix-symmetric/series.jsonl`、`matrix-asymmetric/series.jsonl`；HPCC 报告中也归档有 `queue_port_series.csv.gz`。它们是 BFRT 队列/端口采样，不是逐个 INT 包的队列事件。
- HPCC 的 `<prefix>-control.csv` 格式为 `time_s,id,acked,window_bytes,rate_Bps,utilization,queue_cells,capacity_Bps,retransmissions`。`time_s` 是发送端处理 ACK 时记录的相对时间，`queue_cells` 是 ACK 携带回来的 INT 队列样本。当前格式没有 switch ID、egress port、queue ID 或 switch timestamp。报告所述完整 control trace 曾保存在各 Host 的 `/root/complete-h1.tar.gz`、`complete-h2.tar.gz`、`complete-h3.tar.gz`，但这些包不在 Git；使用前需现场核实仍存在。

因此，建议把「接收端 CE 事件」和「交换机 BFRT 队列占用」作为主图；INT control trace 作为另一种测量单独展示，并明确时间戳语义。不要把累计 `delivered_ce` 标成逐包接收曲线。

## A. 采集真实 CE 接收事件

### 1. 固定实验条件

在运行前记录：实验 run ID、日期、拓扑/流量矩阵、DCTCP 算法与服务端端口（当前为 TCP 5501）、P4 pipeline 和控制器版本、各出口整形状态、流量配置/seed、接收端接口及 offload 状态。每次测试须按 `WORKFLOW.md` 及当次授权核对当前 pipeline、控制器、端口和整形；不得为抓包自行切换 pipeline 或另起控制器。

DCTCP 接收端是 H3（`192.168.3.2`）。在 H3 的 root terminal 中，创建唯一 run 目录并保存接口/offload 状态：

```bash
RUN_ID="ecn-$(date -u +%Y%m%dT%H%M%SZ)"
OUT="/root/p4-ecn-timeseries/$RUN_ID"
mkdir -p "$OUT"
date -Ins > "$OUT/started-at.txt"
ip -s link show dev eth0 > "$OUT/eth0-before.txt"
ethtool -k eth0 > "$OUT/ethtool-k.txt"
```

如果 `ethtool` 不可用，将缺失情况记录在 run 说明中；不要为了得到更漂亮的曲线擅自改变 offload 配置。GRO/LRO 可能令抓包帧与线上报文的对应关系变复杂，须记录其状态。若经实验负责人同意临时关闭 offload，保存变更前后设置并在测试后恢复。

### 2. 从流量开始前启动完整抓包

在 H3 专用 terminal 运行以下命令；捕获开始后再启动既有 DCTCP 实验流程。不要同时在同一端口启动另一服务，也不要改变既有 workload 的参数：

```bash
tcpdump -i eth0 -nn -s 0 -B 4096 -U \
  -w "$OUT/h3-ecn.pcap" 'tcp port 5501'
```

抓包结束后，在该 terminal 用 `Ctrl-C` 正常停止，并保存 tcpdump 输出的 received / captured / kernel dropped 统计。随后记录接口计数：

```bash
ip -s link show dev eth0 > "$OUT/eth0-after.txt"
sha256sum "$OUT/h3-ecn.pcap" > "$OUT/SHA256SUMS"
```

若 kernel dropped 非零，必须在图表/报告中标出捕获不完整；不得把 pcap 包数当作完整真值。抓包含测试负载，按实验数据妥善保管，不要上传到非项目存储。

### 3. 验证 ECN 协商与 CE/ECE

离线分析前先查看 SYN 协商、接收方向 CE 数据及返回方向 ECE ACK。若分析机安装了 Wireshark CLI，可执行：

```bash
PCAP="$OUT/h3-ecn.pcap"

tshark -r "$PCAP" \
  -Y 'tcp.port == 5501 && tcp.flags.syn == 1' \
  -T fields -E header=y -E separator=, -E quote=d \
  -e frame.time_epoch -e ip.src -e ip.dst -e tcp.flags \
  > "$OUT/ecn-handshake.csv"

tshark -r "$PCAP" \
  -Y 'tcp.dstport == 5501 && ip.dsfield.ecn == 3' \
  -T fields -E header=y -E separator=, -E quote=d \
  -e frame.time_epoch -e frame.len -e ip.len -e tcp.len -e ip.src -e ip.dst \
  > "$OUT/ce-events.csv"

tshark -r "$PCAP" \
  -Y 'tcp.srcport == 5501 && tcp.flags.ack == 1 && tcp.flags.ece == 1' \
  -T fields -E header=y -E separator=, -E quote=d \
  -e frame.time_epoch -e frame.len -e tcp.ack -e ip.src -e ip.dst \
  > "$OUT/ece-acks.csv"
```

预期方向：H3 收到的 CE-marked DCTCP 数据包目的端口为 5501；H3 发出的带 ECE 的 ACK 源端口为 5501。握手中 SYN 的 ECN 能力位应符合 DCTCP 协商。若没有协商成功、没有 CE 包，或只有 ECE ACK，先核对 pcap、socket/内核状态和交换机标记配置，不能把零值解释成拥塞不存在。

`ip.dsfield.ecn == 3` 是 IPv4 CE codepoint。这里统计的是 H3 抓包点观察到的 CE-marked TCP 包；`frame.len` 是抓到的帧长，`ip.len` 是 IP 包长，`tcp.len` 是 TCP payload 长度。它们不是互换的度量。重传会再次成为接收事件，不能把 CE 包数或 TCP payload 字节直接称为唯一应用交付字节。ECE 是接收端反馈信号，也不是 CE 包数量的一对一计数。

### 4. 生成接收事件时间序列

对 `ce-events.csv` 使用 `frame.time_epoch` 作时间轴。以该 run 首个有效测量数据包时间或 workload 记录的开始时间作为 `t0`，按固定 100 ms 桶计算：

```text
bin = floor((frame.time_epoch - t0) / 0.1)
ce_packets_per_bin = 每个 bin 中的 CE 事件行数
ce_ip_bytes_per_bin = 每个 bin 中 ip.len 的和
ce_tcp_payload_bytes_per_bin = 每个 bin 中 tcp.len 的和
```

至少输出并保留一份 `ce-timeseries-100ms.csv`，字段为 `time_s,ce_packets,ce_ip_bytes,ce_tcp_payload_bytes`。可再从 `ece-acks.csv` 生成单独的 `ece_ack_packets` 时间序列，但不得与 CE 数据包曲线合并成同一计数。不同 run 分别将时间归零后再比较，不要把不同日期的 epoch 时间直接叠图。

图表建议：横轴为 workload 相对时间（秒），纵轴为每 100 ms 的 CE-marked 接收包数；如需流量视角，另画 CE TCP payload bytes/s（桶字节数除以 0.1）。图注说明桶宽、抓包点、端口、丢包数、offload 状态，以及计数是抓包观察值而非去重后的应用交付量。每个条件有多次 run 时，先按相同相对时间桶分别计算，再画 run 间中位数和分位带；不要先拼接不同 run 的绝对时间。

## B. 绘制 ECN 与 HPCC 的交换机队列时间序列

### 现存数据与字段

1. ECN 基线：`/home/cx-li23/p4-final/results/cdf-2026-12-02/matrix-final/matrix-symmetric/series.jsonl` 和 `matrix-asymmetric/series.jsonl`。文件含 `time_epoch`、队列 usage/watermark/drop 和端口计数等 BFRT 采样。
2. ECN / HPCC 比较数据：`docs/experiments/2026-12-08-hpcc-performance/queue_port_series.csv.gz`，字段 `block,time,port,queue_cells,tx_bytes,drops`。其中 `old-symmetric`、`old-asymmetric` 是历史 ECN/DCTCP 运行，`hpcc-symmetric`、`hpcc-asymmetric` 是 HPCC 运行，另有 `fair-tcp`。优先用此文件重画同一套 BFRT 指标的 ECN/HPCC 对照图。
3. 对照物理出口时，按当次拓扑核实 dev_port / queue 映射。交接记录的 H1/H2/H3 对应 dev_port 132/133/134；队列范围分别为 0–7、8–15、16–23。不要只凭队列编号猜测目的端口，运行前后都应确认 pipeline 映射。

将每个 `block` 独立归零：`t_rel = time - block 的首个采样时间`。按 block、port 分组画 `queue_cells × 80 bytes/cell` 随相对时间变化；需比较算法时，分面显示 port，分别标出 ECN 与 HPCC。`tx_bytes` 可另作吞吐量曲线；`drops` 是累计计数时，应先按同一 port 做相邻样本差分得到区间 drop 数，处理计数器重置/回绕并注明。队列 watermark 是历史峰值，不应冒充当前占用曲线。不同日期或不同 block 的绝对时间不可直接对齐。

历史 BFRT 队列序列的采样间隔约 100 ms。图中应保留这个时间分辨率，不能插值后声称获得更高频率。优先绘制当前 queue usage；对多 queue 汇总到 port 时，依据原始 JSON/采集代码确认是求和还是最大值，并在图注写明，不能混用聚合口径。

## C. 后续采集和展示 INT 队列样本

HPCC native sender 的 `<prefix>-control.csv` 逐行记录 ACK 到达处理时的控制状态，字段为：

```text
time_s,id,acked,window_bytes,rate_Bps,utilization,queue_cells,capacity_Bps,retransmissions
```

实现中每流最多约每 1 ms 记录一次（最终 ACK 也会记录）。`queue_cells` 来源于 ACK 回显的 INT 样本；它表示发送端收到反馈时观察到的队列值，**不是交换机发包时刻的 INT 时间戳**。可按 flow id 画 `queue_cells × 80 bytes/cell` 对 `time_s`，或在 100 ms 桶内按 flow 分组汇总中位数/P95；不要把多个流的队列快照相加，因为它们可能是同一物理队列的重复观察。

当前 CSV 不含 switch ID、egress port、queue ID、原始 INT 时间戳，因此无法仅凭它生成可信的“每个交换机/端口/队列的 INT 时序”。若下一轮需要这类图，应在采集格式中同步保存 ACK 到达相对时间、INT 原始时间戳、switch ID、egress port、queue ID、flow ID，并保留原始 ACK/INT 证据；另把 BFRT 硬件队列序列作为独立数据源，用拓扑和时间校准做并列验证。改动采集格式后先做小规模验证，再跑正式矩阵。

报告曾记录完整 control trace 在 H1/H2/H3 的 `/root/complete-h1.tar.gz`、`/root/complete-h2.tar.gz`、`/root/complete-h3.tar.gz`，及 H1 的合并归档中。它们不在 Git；绘制前由用户在对应 Host 确认归档仍在、解包后核对 run ID / flow ID / 时间单位与文件哈希。已提交的 `queue_port_series.csv.gz` 是 BFRT 队列序列，不可替代这些 INT control trace。

## 推荐交付目录与复核清单

每次新采集使用单独 run 目录，至少保存：

- 原始 `h3-ecn.pcap`、SHA-256、tcpdump 结束统计；
- NIC/offload 状态、接口计数、测试配置和启动时间；
- `ecn-handshake.csv`、`ce-events.csv`、`ece-acks.csv`、`ce-timeseries-100ms.csv`；
- BFRT 原始采样及转换后的 CSV；若有 INT control trace，保留原始文件并记录来源 Host、run ID 和字段说明；
- PNG/PDF 图及图注，说明观测点、时间基准、桶宽、单位、丢包/缺失和聚合方法。

复核时确认：ECN 协商有效；捕获确实覆盖完整 workload；CE/ECE 方向和过滤条件正确；tcpdump kernel drop 为零（否则显著标注）；所有曲线使用相同 run 内的相对时间；CE 事件、ACK-carried INT 样本、BFRT 队列占用分开标注。完成前先核对文件哈希与 run 配置，不覆盖既有原始证据。\n