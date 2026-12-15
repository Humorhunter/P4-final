# 数据解释与交接

## 从输入到一次结果

按 [planned-rounds.csv](planned-rounds.csv) 的 order 找到实验。表的 status 是生成顺序时写入的 planned，实际成功状态见 [audit.json](analysis/audit.json)、[rounds.csv](analysis/rounds.csv) 和每轮的 ok.json。source 为 12 月 8 日原始清单的相对来源，本次随仓库提交的副本位于 [plans](plans)，逐份用 SHA-256 比对，未沿用旧性能结果。按 scenario、dataset、seed_or_repeat、bottleneck_hop 及源清单 SHA-256 匹配三种实现。每个输入都切换两次瓶颈位置，算法顺序轮换。

单次结果的基本单位是一次完整回放。WebSearch、FbHdp、AliStorage2019、GoogleRPC2008 为流大小分布的名称。源宿、到达偏移和字节数都以固定清单为准。每份清单 300 条样本流，burst 另外保留流 301 和 302。全互联和非对称使用相同清单，两者通过逐目的端速率配置区分。公平性的 11、22、33、44、55 表示相同 1 GiB 双流的五次重复。

| 文件 | 用途 |
|---|---|
| [rounds.csv](analysis/rounds.csv) | 每轮的计时、吞吐、重传、主机、限速和队列采样摘要 |
| [flows.csv.gz](analysis/flows.csv.gz) | 以 order 和 id 联合索引的逐流记录，kind 区分 cdf、background、long |
| [matched.csv](analysis/matched.csv) | 同一流量、同一瓶颈的三算法结果，含配对比值和轮号 |
| [by_workload.csv](analysis/by_workload.csv) | 每个场景、数据集、瓶颈位置、算法五次重复的最小值、中位数、最大值 |
| [sensitivity.csv](analysis/sensitivity.csv) | 全样本及排除 HPCC 接收缓冲丢包条件后成组三元对照，只包含工作负载 |
| [swap.csv](analysis/swap.csv) | 固定算法和清单，第二跳限速相对第一跳限速的配对比值、队列位置和逐跳负载 |
| [ports.csv](analysis/ports.csv) | 每轮每目的端两跳的字节和读回限速，包含反向 ACK |
| [host_pressure.csv](analysis/host_pressure.csv) | UDP 接收缓冲丢弃计数有增量的轮次，分别列出 H1、H2、H3 |
| [queues.csv.gz](analysis/queues.csv.gz) | 六条队列的每个采样点，含读数持续时间与原始计数器 |
| [sparse_queue_samples.csv](analysis/sparse_queue_samples.csv) | 有效窗口中不足 10 次 BFRT 读数的轮次，保留原始性能结果 |
| [failures.csv](analysis/failures.csv) | 无有效完成标记的实验尝试，空表表示没有失败尝试 |
| [packet-pairs.csv](wire/packet-pairs.csv) | 独立抓包，逐条对应 DATA 和回显 ACK，不计入正式回放 |

## 计时和分位数

每轮启动前，每台 Host 和交换机进行九次时间往返，用最小 RTT 的请求估算时钟差。调度起点为交换机计划时间映射到各端的本地时间。启动偏差为实际开始减清单偏移。单条流的时间差只用发送端本地单调时钟。实际开始轻微早于计划的微秒级差异保留。

TCP 用应用发起连接到读到完整交付回执作为主 FCT。data_ms 从应用准备写入首段到回执，去除建连及事件循环交给流对象的耗时。HPCC 从发送循环首次处理该流到累计确认全部载荷，data_ms 等于 FCT。两者起点均为应用观测，无法等同网卡首字节上线路径。每轮对 300 条 cdf 取线性插值分位数，排序后使用零基位置 (n−1)p。组内再对五个种子分别报告中位数和范围。五个种子的波动不能当作置信区间。

批次 goodput 以全部确认的有效载荷位数除以最早流开始到最晚确认的跨度，含背景流。总出口速率使用计划起点之前最近一次、最晚确认之后第一次的 BFRT 采样，以三个第二跳出口寄存器的增量和除以对应的采样跨度。含首部、ACK、重传以及可能出现的 ARP，排除 EtherType 0x88b5 的管理帧。采样边界不同，短批次的出口速率可能低于 goodput。各跳字节数按连续点做模 2³² 差分。两跳读数会受到读取先后、边界、丢弃和本地 ARP 应答影响，不能直接把差值换算为丢包数。

双长流统计使用 H3 共同接收时钟在第 1、5 秒的累计交付字节，边界在线性相邻样点间插值。两个速率 x、y 对应的 Jain 指数为 (x+y)² / [2(x²+y²)]。每轮检查两条流在该时间段都处于活动状态，保留边界样点间距。


## 区分重传和丢弃

跨协议的主要重传指标是至少发生一次重传的流占比。按全工作负载统计时分母含 burst 背景流，同时提供单独的 CDF 占比。TCP 的次数为内核 tcpi_total_retrans，字节为 tcpi_bytes_retrans，可能含协议记录头等开销。HPCC 的次数为重新发送的 DATA 段，字节按实际载荷累加，末段填充不计。每 GiB 次数以重传计数除以应用有效载荷的 GiB 数，重传字节比例也以应用载荷为分母。两端分段、计时器及 ACK 恢复机制不同，次数和字节比例均不能解释为网络丢包率。

HPCC 的 UDP RcvbufErrors 按每个 Host 的网络命名空间 SNMP 计数做轮前轮后差。接收端可能丢 DATA，发送端也可能丢 ACK。它不是逐流计数，不能从重传次数中直接减去，也不能单独归因于网卡或交换机。敏感性分析对同一条件的三种实现一同排除，仍按完整三元组比较。筛选后多为主机压力较小的负载，不能用来取代全部回放的结果。

## 队列与负载

BFRT 按约 40 ms 目标间隔采样。用计划开始到最后确认之间的记录，在每个时刻对有数据发往的目的端按跳分别取最大 usage_cells，再计算一轮的 p95 和最大观察值。每轮完整时间序列仍保留三条路径。小于 10 个点单独标注，阈值只是报告中的采样密度提示。瞬时尖峰可能被遗漏。watermark_cells 为累计水位。drop_count_packets 存在设备延迟刷新，例如第 1 轮出现大量 TCP 重传，196 口的累计计数在第 2 轮约 0.92 秒才跳变。故保存该计数原值，不按轮把变化归到某一算法。

swap.csv 逐一对调限速位置，记录每轮两跳的最大采样值。两跳都未观测到 820 cells 时标记 below_820，其余区分配置的慢速跳更高、另一跳更高或相同。820 仅用于依照实验的 CE 门限作描述性分组。HPCC 的 int_slow1_fraction 和 int_slow2_fraction 是该轮保存的控制采样中，配置慢速跳的平滑负载较大的次数占比，排除平局和初始化样点。样点按流抽取，分母是有效控制记录数，不能当作持续时间占比。

## 可比较范围

受测对象是同机双跳下的 Linux TCP 与用户态 UDP 适配。三种实现共用流量输入、路径、速率配置和应用确认终点，连接建立、定时、发送调度、分段、反向 ACK 和主机处理成本仍有差异。特别是小流量批次，启动偏差和连接开销可能占较大比例。这里只描述本次配置的实测表现，不推断论文中的 RDMA、SmartNIC、真实多机拓扑或更大规模数据中心的算法排名。
