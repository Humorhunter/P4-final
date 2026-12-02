# 三端多出口拓扑：已实现工具与运行步骤

2026-11-30，`codex/topology-workload-plan`。限定 P4-101 一台交换机；用户授权创建 Host，现使用 9/0、9/1、9/2 三个容器。

## 1. 实现状态

- 四份公开 CDF 已保存在 `workloads/hpcc/`，来源固定到上游 commit，并有 SHA-256 校验。
- 原 P4 和静态路由已覆盖三端子网。本次复用 P4 数据面，只更新 C 控制器静态目的 MAC 为 P4-101 的实际值，编译并启动了专属实例。
- 新增三端配置、Host 地址与路由检查/补齐、六方向连通性检查、四种流量计划、并发 iperf3 执行器、BFRT schema 检查/整形备份恢复/原始计数采集。
- 本地测试覆盖计划隔离、缺失地址/路由、冲突拒绝、开始时间过期、整形中途失败恢复、原配置恢复与数据校验。
- **已真机部署并验证。** 六方向互通、双源汇聚、六方向并发、热点轮换、不对称容量和八连接有限字节传输均已实际执行；测量值和无效试验说明见部署记录。最终恢复原整形、停止本轮 Host 测试进程，转发控制器继续运行。

## 2. 文件与逻辑拓扑

| 文件 | 作用 |
| --- | --- |
| `topologies/three-host.json` | 三个既有地址、MAC、设备端口、pipe 和整形配置 |
| `scripts/topology.py` | CDF 校验、Host 准备、连通性检查、流量计划生成 |
| `scripts/host_traffic.py` | 定时长流 iperf3 测试，拒绝用它验证有限字节突发 |
| `scripts/burst_traffic.py` | 每连接指定字节、接收 SHA-256 校验及完整回执 |
| `scripts/program_host_macs.py` | 按已核实配置更新静态 MAC，备份并回读 |
| `scripts/summarize_host_results.py` / `summarize_switch_series.py` | 汇总接收吞吐、实际队列映射和端口字节差 |
| `scripts/switch_topology.py` | 绑定已有 pipeline，检查 schema、备份/调整/恢复整形、采集原始硬件计数 |
| `tests/test_topology.py` | 本地配置及失败路径测试，不接触硬件 |

```text
H1 (192.168.1.2, 9/0) <--> Tofino <--> H2 (192.168.2.2, 9/1)
                             |
                             +------> H3 (192.168.3.2, 9/2)

每台 Host 同时具备发送和接收角色，建立六个有向通信对。
每个目的出口有自己的队列和容量；仍是一跳网络。
```

已实现的场景：

- `fanin`：H1/H2 → H3。
- `all-to-all`：六个方向同时运行，每个源目的对独占 iperf server 端口。
- `hotspot`：依次向 H3、H2、H1 汇聚，阶段之间留 3 秒，所有连接按自己的测试窗口完成。这是初版分阶段热点验证，尚未加入持续的低比例背景流。
- `incast`：H1/H2 按计划同时启动指定字节数的流组。`--parallel` 是每源逻辑流数；不能描述为同数量物理发送主机。实际启动时间误差会记录，使用 `burst_traffic.py` 检查每连接完整字节和 SHA-256 回执；Python 调度不能保证微秒级同步。

对称配置每出口 2G；不对称配置 H1/H2/H3 分别 1G/1.5G/2G。它们已经完成一次真机验证，测试后恢复为关闭端口 max-rate 整形。三端共享平台提供的 enp202s0n；对称场景三个出口各约 1.87 Gbit/s 应用吞吐，尚不能据此推断更高负载下宿主机/Trunk 的容量。不要拿历史 5G 单出口和新 2G 出口的吞吐直接比较算法好坏。

## 3. 数据检查与计划生成（本机）

在仓库根目录执行：

```bash
python3 scripts/topology.py verify-data
python3 -m unittest discover -s tests -v

python3 scripts/topology.py plan all-to-all --seconds 10 --parallel 1 --output results/all-to-all/plan.json
python3 scripts/topology.py plan hotspot --seconds 10 --parallel 2 --output results/hotspot/plan.json
python3 scripts/topology.py plan incast --parallel 8 --burst-bytes 65536 --output results/incast/plan.json
```

输出文件拒绝覆盖；新的一轮使用新目录。计划中的端点、并发数、阶段、端口和预定起始偏移全部可审阅。此处是固定流量拓扑验证，不是从 CDF 采样；公开分布生成器和短流 FCT 执行器仍是下一步。

通过网页终端传入打包文件，或用平台实际提供的文件上传入口传入 `scripts/`、`topologies/` 和同一份 `plan.json` 到三个现有 Host，保持相对目录结构；或使用已经授权的文件传输方式。不要假定 Host 网页终端支持 SSH，也不要为了传文件重建容器。Host 需要 Python 3、支持 JSON 的 iproute2、ping、iperf3。

## 4. Host 准备与六方向验证（各 Host）

以下以 H1 为例，H2/H3 替换主机参数：

```bash
# 只读列出缺失项；MAC 和已存在路由冲突会阻止操作
python3 scripts/topology.py host h1
# 仅在确认后补齐缺失实验地址/子网路由；不更改管理地址或默认路由
python3 scripts/topology.py host h1 --apply
# 保存路由查询和实际 ping 输出
python3 scripts/topology.py check-host h1 --output results/connectivity-h1.json
```

三个 Host 均运行后得到六方向证据。另用 tcpdump 和交换机端口计数确认真实路径；MAC 变化必须先同步静态表，不能绕过检查。脚本不自动修复端口 DOWN、管理网络或未知路由冲突。

## 5. 交换机：检查、备份、整形与恢复

先按 `HANDOFF.md` 检查现有 switchd/contrl_test，使用另外的管理 shell；不要重复运行控制器。进入已配置 SDE 的 Python 环境：

```bash
source /root/bf-sde-9.13.0/set_sde.bash
cd /home/cx-li23/p4-final
python3 scripts/switch_topology.py --client-id 7301 inspect
python3 scripts/switch_topology.py --client-id 7302 snapshot
```

client-id 仅是示例，每次确认没有与其它运行中的客户端冲突。此平台同一 pipeline 同时只允许一个 BFRT Python 客户端绑定；计数采集运行时不要另开 apply/restore，须先等采集退出。脚本从实际 schema 匹配唯一的 port shaping/scheduling 表，字段不匹配会退出；配置前还必须读到 `unit=BPS`。首次上机若版本字段不同，先保存 `inspect` 输出核对 SDE，再修适配，不跳过检查。

在明确进行本轮实验、原值核验完毕后：

```bash
python3 scripts/switch_topology.py --client-id 7303 apply \
  --profile symmetric-2g --backup results/all-to-all/shaping-before.json \
  > results/all-to-all/shaping-after.json
```

先在执行 shell 创建 `results/all-to-all/`（shell 的输出重定向早于脚本创建目录）；备份文件禁止覆盖。脚本在写硬件前落盘原值，改写三个既有端口的最大速率、burst 和使能，并回读。允许硬件量化的小幅速率变化，实际值必须写进结果。中途异常或可捕获的中断会尝试恢复全部端口；断电、SIGKILL 或连接中断可能需要手动恢复。

实验结束恢复，仍需使用备份对应的同一台设备和 pipeline；备份中的 localhost 地址本身不能证明是同一物理设备：

```bash
python3 scripts/switch_topology.py --client-id 7304 restore \
  --backup results/all-to-all/shaping-before.json
```

成功返回前会回读原速率、burst、provisioning 和开关。工具不修改路由、PFC、端口速率/启停或其它整形参数。出现恢复失败时保存错误，按备份逐端口核对，不重新启动 switchd 碰运气。

## 6. 接收端常驻进程与统一发起

三个 Host 先分别运行接收器（下例为 H1），保持前台 shell；另一终端操作同一容器：

```bash
python3 scripts/host_traffic.py serve --host h1 --plan results/all-to-all/plan.json --out results/all-to-all/h1-server
```

H2/H3 用对应名称。查看 `ss -ltnp` 和 server 日志，确认本轮端口监听；`processes_started` 只表示进程仍存活，不能代替实际监听/连通性检查。已有端口冲突会拒绝启动。Ctrl+C 仅结束该执行器自己创建的 iperf server，不使用 killall。

在所有接收器就绪、计数采集启动后，选定一个至少未来 30–60 秒的 Unix epoch，给三个 Host 使用完全相同的值。例如在协调机器上生成：

```bash
python3 -c 'import time; print(int(time.time()) + 60)'
```

各 Host 执行（将占位数值替换成刚生成的 epoch）：

```bash
python3 scripts/host_traffic.py run --host h1 --plan results/all-to-all/plan.json \
  --out results/all-to-all/h1-client --algorithm cubic --start-at <共同的Unix时间>
```

H2/H3 替换名称和输出目录。三端时钟必须先核对；相同物理宿主机/系统时钟需有证据，不通过这条命令宣称自动同步。

### DCTCP/ECN Host 准备

P4-101 的 Egress 在 `enq_qdepth >= 820` 时，仅把 ECT(0)/ECT(1) 标为 CE；Not-ECT 保持不变，并重算 IPv4 checksum。Tofino 1 的 `enq_qdepth` 单位为 80-byte cells，因此 820 cells 约为 65 KiB，是 DCTCP K 的初始值；正式实验前需用硬件队列观测校准。

在每台实际发送/接收的 Linux Host 上，先检查 DCTCP 内核算法与 ECN：

```bash
python3 scripts/dctcp_host.py
```

若检查提示 ECN 未开启，可显式启用本次运行期设置（需要 Host root；重启后不保留）：

```bash
sudo python3 scripts/dctcp_host.py --enable-ecn
```

此命令只将 `net.ipv4.tcp_ecn` 设为 `1`，不会修改系统默认拥塞控制算法；`host_traffic.py --algorithm dctcp` 会在启动前再次预检，发送端通过 iperf3 的 `-C dctcp` 选择算法。接收端也要启用 ECN，以便协商并反馈 CE。Host 终端恢复后再执行这些命令并用抓包核验 ECT/CE 与 TCP ECE。

`tcp_ecn=2` 只对入站连接启用 ECN，预检会拒绝它，因为发送端需要对出站连接启用 ECN。该 sysctl 是 Host 范围设置，会影响新建 TCP 连接；启用前记录原值（`sysctl -n net.ipv4.tcp_ecn`），实验结束后用 `sudo sysctl -w net.ipv4.tcp_ecn=<原值>` 恢复。

客户端记录计划时间、实际进程启动时间、偏差、单调时钟时长、完整 iperf JSON、stderr、返回码及最终状态。超过起始容差、超时、iperf 的 JSON error 即使 exit code=0、无效结果都不能算成功。首次连接/发包时刻仍包含进程及 TCP 开销，`elapsed_process_seconds` **不是短流 FCT**。

`--start-at` 只用于场景调度，不能用未校准的跨 Host 时间差算链路延迟。本执行器适合秒级场景与长流基线；严格同步 incast 和高频小流另需常驻应用级发送器。

### 有限字节汇聚（incast 计划）

不要用 `host_traffic.py run` 执行有限字节计划。实测 iperf3 3.19 的短 `-n` / `-P` 组合出现总字节与每流预期不符、接收统计为零但 exit=0，不能作为交付成功或 FCT 证据。旧试验保留在 `sym-incast`，汇总时标记无效。

先停止本轮 iperf 接收器，再在 H3 启动（不要杀其它人的进程）：

```bash
python3 scripts/burst_traffic.py serve --host h3 --plan results/incast/plan.json --out results/incast/receiver --timeout 60
```

在 H1/H2 用同一个未来时间启动，修改 host 和输出目录：

```bash
python3 scripts/burst_traffic.py run --host h1 --plan results/incast/plan.json --out results/incast/h1 --start-at <共同的Unix时间>
```

默认使用 CUBIC。接收器逐连接核对流编号、字节数和 SHA-256，再发送应用回执；发送器收到匹配回执才记录成功。记录的 `connect_to_ack_ns` 包括建连、数据传输和应用回执，不等于纯网络延迟。服务器收完预定连接后退出；超时/截断/数据错误都不算成功。当前仅用来验证有限字节汇聚，公开 CDF 调度与统计型 FCT 实验尚未实现。

## 7. 硬件采集与判定

在交换机上，开始前/结束后取快照；也可在测试窗口内低频采样：

```bash
python3 scripts/switch_topology.py --client-id 7305 capture --output results/all-to-all/counters-before.jsonl
python3 scripts/switch_topology.py --client-id 7306 capture --seconds 20 --interval 1 --output results/all-to-all/counters-series.jsonl
python3 scripts/switch_topology.py --client-id 7307 capture --output results/all-to-all/counters-after.jsonl
```

每个样本保留端口统计、TM 端口/队列映射与队列原始键值、采集时间和查询耗时。TM 队列按实际 pipe 枚举，分析时必须按映射选对应端口，不能直接把所有队列加总。查询报错会保存并让工具失败，不能把缺失表当零计数。

低频控制面查询会漏掉短突发；历史 watermark 不是本轮峰值。端口字节/丢包用前后差值，读取跨表非原子，需要注明采集窗口。在线字节和 iperf 应用吞吐不是同一口径。

验收至少包含：

1. 六个方向路由/ping、抓包和端口计数吻合。
2. 对称场景三个出口读回目标速率；每出口合计吞吐与容量相符，主机/Trunk 未先成为瓶颈。
3. hotspot 三阶段分别看到目标出口流量，不将旧流强制改目的地。
4. 不对称场景各出口符合自己的限速；同一算法各轮使用相同配置。
5. 终止测试后仅本轮进程结束，恢复原整形成功，所有结果保存。

## 8. 当前部署与后续

SSH 入口现为 `ssh -i ~/.ssh/id_ed25519_2023030030 -p 20001 cx-li23@166.111.238.181`；项目位于 `/home/cx-li23/p4-final`。用户建立的 `p4final` tmux 中保留 root shell。三个网页 Host 的项目均位于 `/root/p4-final`。

P4-101 的 Host MAC 为 `02:00:00:00:00:01/02/03`（最后一字节依次对应 H1/H2/H3）；原 P4-104 的 MAC 不适用。控制器静态配置和 topology JSON 已同步。已运行的实例可用 `scripts/program_host_macs.py --client-id <空闲ID> --backup <新文件>` 更新并回读，不必重启 ASIC。启动控制器前仍需重新编译最新 C 配置。

实际部署、测试证据与限制见 `DEPLOYMENT_2026-11-29.md`。公开 CDF 工作负载生成与常驻短流执行器，以及 ECN/DCTCP、HPCC/INT 仍是后续工作。当前保存数据不代表已经用其跑过实验。
