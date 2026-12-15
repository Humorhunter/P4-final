# P4-101 双跳回放与复核

## 离线复算

在本目录执行。前三步使用 Python 3.8 或更新版本的标准库。画图使用 NumPy 和 Matplotlib，本次绘图版本为 NumPy 2.5.5、Matplotlib 3.11.2。独立抓包复核使用标准库。

```bash
python3 -B archive.py unpack
python3 -B audit.py
python3 -B compare.py
python3 -B plot.py
python3 -B wire.py
```

`archive.py unpack` 核对六个分包的 SHA-256，只在 `runs/session1/records` 解出按轮组织的文件，拒绝覆盖内容不一致的记录。已有原始记录时也可直接指定 `audit.py --root 记录目录 --out 结果目录`。用 `--partial` 只核对已完成轮次，正式报告使用完整校验。解包和分析无需 sudo。

每个 `rNNN-尝试号` 目录含三份 Host 文件 `h1.z`、`h2.z`、`h3.z`，以及 `meter.z`、`meta.json` 和 `ok.json`。压缩文件为 zlib 压缩的 JSON。例子查看第三轮发送端日志和控制采样前两行。

```python
import json
import zlib
from pathlib import Path

p = Path("runs/session1/records/r003-1")
h1 = json.loads(zlib.decompress((p / "h1.z").read_bytes()))
print(h1["files"]["run.log"])
print(h1["files"]["hp-control.csv"].splitlines()[:2])
```

`meta.json` 记录输入、6 队列速率读回、发令前各 Host 的最小往返时间和时钟偏移。Host 的 `meta` 记录启动命令、UDP SNMP 计数、哈希和退出状态，`files` 保留实际日志和结果。TCP 文件含发送端逐流记录和接收端完整交付确认。HPCC 文件含逐流 CSV、控制采样、发送和接收进度序列。交换机 `meter.z` 的每条 `points` 依次为读数开始与结束的 Unix 纳秒时间、各寄存器索引下的 [当前 cells，累计水位 cells，累计丢弃包数，32 位出口字节]。时间按两次读时钟的中点对齐，各队列并非同时读出。

## 路径与限速

P4-101 上的一次内部回流让每份数据和反向 ACK 各经历两次入口、排队和出口。入口由固定的源 IP、目的 IP 和实际物理口共同决定。返回路径按其自己的目的端选队列。两跳共享同一 ASIC 及片上流量管理器，没有第二台交换机和独立的交换机间物理链路。

| 目的 | 容器 IPv4 / 网关 | 第一跳 dev / 物理队列 / 索引 | 第二跳 front / dev / 物理队列 | 非对称慢速目标 |
|---|---|---|---|---:|
| H1 | 192.168.1.2 / 192.168.1.1 | 68 / 0 / 68 | 9/0 / 132 / 0 | 1 Gbps |
| H2 | 192.168.2.2 / 192.168.2.1 | 68 / 1 / 500 | 9/1 / 133 / 8 | 1.5 Gbps |
| H3 | 192.168.3.2 / 192.168.3.1 | 196 / 0 / 196 | 9/2 / 134 / 16 | 2 Gbps |

普通配置每个目的端的目标慢速为 2 Gbps，另一跳为其两倍。非对称场景沿用全互联清单，调整的是各目标的整形速率。每次比较在同一目的、同一容量组合下对调两跳，六条队列都用 9216 B 突发参数。BFRT 返回 kbit/s，乘 125 写入以 B/s 为单位的 INT 容量字段。按队列分别维护 32 位字节计数，H1 与 H2 共享端口 68 的两条队列独立计量。只用三个第二跳出口算合计流量。

Linux TCP 使用单连接单流、完整交付回执、`TCP_NODELAY` 和内核 `TCP_INFO`。发送和监听 socket 都显式设置拥塞控制。检查 DCTCP 的 ECN 协商和内核 DCTCP 状态。两跳均在入队深度达到 820 cells 后给 ECN 可标记 TCP 包写 CE 并重算 IPv4 校验和。普通 CUBIC 使用本机原有 ECN 设置。

HPCC 使用单线程 C++ 可靠 UDP、1200 B 有效分段上限、36 B 基础头和两个 24 B 校验补偿槽，末段补齐。每个 DATA 返回一份带相同槽的 ACK。发送端逐跳估计链路负载，以较大值调窗，并对窗口限速。基础 RTT 参数 250 µs，目标利用率 0.95，每次加性增长 1200 B，发送上限 10 Gbps。控制采样每流相隔至少约 5 ms，另保留完成点。控制采样间隔与逐 ACK 更新间隔不同。发生重传时按有效分段长度记重传字节，原始 UDP 没有 IP 层分片。


## 在实验平台重跑

仅限归组的 101，运行前确认同组无人使用。运行目录为 `/home/cx-li23/p4-final/docs/experiments/2026-12-15-twohop-630`，依赖仓库根目录的 `scripts/switch_topology.py`，使用该设备的 SDE 9.13.0 环境。历史快照和记录只读保留。新一轮先把目录中的源文件、清单和 plans 放入同层全新的实验目录，下述命令均在新目录执行。以下为实际运行步骤的可复用写法。

1. 在三个容器确认 `eth0` 的 MAC 分别为 `02:00:00:00:00:01/02/03`、IP 和网关与上表相符，已有 Python 3、g++、ping、CUBIC 和 DCTCP。在独立目录放入 `bootstrap.py`。在交换机已授权 root 终端执行以下命令，记下回放包哈希。预检要求当前程序是未改动的单跳 hpcc_int，三端链路正常且空闲。

```bash
bash build.sh
python3 -B deploy.py
python3 -B control.py baseline runs/precheck.json --idle
pgrep -ax hpcc_ctrl
```

2. 每台 Host 在自己的新目录设置相应的 HOST 编号 1、2、3 和上一步的 BUNDLE 哈希，运行接收进程。所有容器使用同一个哈希。脚本只接收固定路径的文件，按整包 SHA-256 校验，拒绝覆盖。可在独立终端或限时的后台会话执行。

```bash
python3 -B bootstrap.py "$HOST" "$BUNDLE" &&
g++ -O2 -std=c++17 hpcc_630.cpp -o hpcc &&
python3 -u -B agent.py "$HOST"
```

3. 交换机执行以下命令，PID 为刚核实的原控制器进程号。窗口脚本限定设备、路径、原程序、配置哈希和流量状态，等待 `EXPERIMENT_READY`。本次 CPU 接口原为 DOWN，无需配置地址。若 21/0 没有载波，确认对应 dev_port 64 并仅对这个实验口在 BFRT 中禁用再启用，等到交换机和 Linux 两侧均为 UP。本次用了该恢复步骤。保持窗口运行，另一终端在同目录下发清单和启动回放。

```bash
python3 -B -u window.py "$PID" session1 --start --seconds 18000
```

```bash
python3 -B -u deploy.py 1 2 3
python3 -B -u campaign.py session1
```

4. `campaign.py` 先检查三端程序和输入哈希及六方向 TTL，再按编号回放。每轮独立子进程，TCP 到达后建连，HPCC 使用 UDP 50000。普通轮次 35 秒时限，长流 90 秒。每轮将端点数据压缩回传并核对哈希和所有流的交付字节，完成后才生成 `ok.json`。同窗口重跑命令会跳过已有完成标记的轮次，保留失败尝试。需要暂停时创建 `runs/session1/pause`，在轮次边界生效。恢复前移走 pause 标志并确认无在途子进程。协调流量使用私有 EtherType 0x88b5，只允许 CPU 和三台指定 Host 之间通信，P4 将它单独计入寄存器 501。约每 250 ms 查询完成状态，状态帧共享同一出口但不计入数据字节。大块结果回传在每轮采样结束后进行。

5. 全部完成后，在交换机用下面命令停止三个空闲的实验进程。独立抓包阶段需要在 Host 另建目录，放入同一份 `bootstrap.py` 并使用 `deploy.py --probe` 的新哈希启动 `python3 -B bootstrap.py "$HOST" "$PROBE_BUNDLE" && python3 -u -B probe_worker.py "$HOST"`。在交换机执行 `python3 -B deploy.py --probe 1 2 3` 和 `python3 -B wire.py --run`，覆盖六个有向对及两种瓶颈位置。完成后重复下面的 stop 命令。若只做离线复现，无需执行任何硬件命令。

```bash
python3 -B -c 'from link import Link; link=Link(); print([link.json(i,"stop") for i in (1,2,3)])'
```

6. 创建 `runs/session1/finish` 让窗口退出，等到 `BASELINE_RESTORED` 后核对 `before.json` 与 `after.json`、CPU 接口和 Host 互通。若只需归档，执行 `python3 -B archive.py pack`，该命令不会重跑实验。

## Live flow panel

See [LIVE-DEMO.md](LIVE-DEMO.md) for the opt-in tmux panel, deployment prerequisites, and safety checks.
