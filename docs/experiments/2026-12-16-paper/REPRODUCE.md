# 三种拥塞控制算法的双跳实验复现

本目录包含 P4-101 上的实验源码、计划、分包数据和离线分析。先读 [交接](HANDOFF.md) 和 [结果](README.md)。当前目录中的 `runs/` 是运行时路径，禁止把旧实验目录当作新一轮输出目录。

## 只复核已完成实验

在本目录执行，使用 Python 3.9 以上版本，基础分析使用标准库。运行绘图需要 Matplotlib、NumPy，本轮分别使用 3.11.2 和 2.5.5。以下操作不会连接或配置交换机。

```bash
shasum -a 256 -c SHA256SUMS
python3 -B archive.py unpack
python3 -B wire.py
python3 -B ce_check.py
python3 -B pilot.py
python3 -B audit.py --out runs/check
python3 -B compare.py --src runs/check
python3 -B report_stats.py --src runs/check
python3 -B hop_trace.py --src runs/check
python3 -B verify.py --out runs/check
python3 -B plot.py --src runs/check --out runs/check-figures
python3 -B summary_figures.py --src runs/check --out runs/check-figures
python3 -B fair_trace.py --src runs/check --out runs/check-figures
```

解包器检查 [分包校验表](raw/SHA256SUMS)，只接受指定文件名和类型。若已有不同内容，程序会拒绝覆盖。分析入口默认从 `runs/session1/records/` 读取本地解包的正式记录。解包目录与交换机在线目录名称不同。

- 每个 `rNNN-尝试号/` 对应一次尝试。成功标记 `ok.json` 包含轮次、字节、采样数和文件哈希。所有失败尝试原样保留，有效统计仅接受每个编号唯一的成功记录。
- `meta.json` 记录输入、六条队列的实际配置、速度编码、起始时刻和时钟偏移。主机记录 `h1.z` 至 `h3.z` 及交换机记录 `meter.z` 都是 zlib 压缩 JSON。主机记录含启动命令、进程 CPU 时间、UDP 计数和完整日志。TCP 使用 `tcp.json`，HPCC 使用 `hp-flows.csv`、`hp-control.csv` 和 `hp-series.csv`。
- [原始帧](wire/) 来自另一次独立校验。每个 JSONL 含一端发送和接收的原始 Ethernet 帧十六进制，`wire.py` 核对两端的 DATA、ACK、地址、TTL、校验和、路径、速度码、时间和字节计数，`verify.py` 生成 [逐包字段](analysis/wire.csv)。
- [部署包](evidence/hardware/host-bundle.z) 记录三端实际收到的源码和全部清单。校验脚本比较解压内容，并单独核对部署时归档的压缩字节。因 zlib 版本不同，新打包的 SHA-256 可能变化。

## 硬件准备和回滚

仅在已分配且无人运行其他实验的 P4-101 上复测。共享工作区为 `/home/cx-li23/p4-final`，使用其 `scripts/switch_topology.py` 和 Tofino SDE 9.13.0。使用独立新目录，例如 `docs/experiments/paper-rerun-01`，只放本目录的源码、CSV 和 `plans/`。不要预先复制旧的 `.build/`、`runs/` 或 `wire/`。切换流水线会暂时影响这台实验交换机的全部端口，先同组确认空闲。

在现有授权的管理终端中检查运行程序、工作目录、CPU 口、原三端口和表项。只有原始 `hpcc_int` 控制器单实例且配置符合 `window.py` 的检查时才使用本流程。旧 PID 不能复用。SDE 未设置时先在授权的 root 终端加载环境。

```bash
source /root/bf-sde-9.13.0/set_sde.bash
pgrep -ax hpcc_ctrl
ip -br link show enp4s0f0
bash build.sh
python3 -B deploy.py
python3 -B control.py baseline runs/precheck.json --idle
```

三台 Host 对应 9/0、9/1、9/2，数据地址为 `192.168.i.2/24`，网关为 `192.168.i.1`，i 依次为 1、2、3。MAC 尾字节依次为 01、02、03，前五字节均为 02:00:00:00:00。通过平台原有终端检查 `ip -br addr show eth0` 和 `ip route`，保留管理地址与其他用户的设置。启动前检查无冲突的回放程序和端口占用。使用现有的 tmux 终端或用新会话进入全新空目录，`HOST` 为编号，`BUNDLE` 为本次 `deploy.py` 输出的哈希。用本目录的 `bootstrap.py`，检查文件 SHA-256 与归档相符。

在交换机的第一个管理终端运行以下命令。变量 `PID` 必须是刚核验的原进程号。窗口上限 18000 秒，提前结束使用下文的 finish 标记。脚本将原进程、固件、表、端口、队列和整形状态逐项核对，检测到不符合的状态会拒绝切换。

```bash
python3 -B -u window.py "$PID" session1 --start --seconds 18000
```

在三个 Host 各自的 tmux 会话中依次执行。第一条命令会等待交换机分发，BUNDLE 校验成功后再编译后面的程序。

```bash
python3 -B /root/p630-1215/bootstrap.py "$HOST" "$BUNDLE"
g++ -O2 -std=c++17 test_paper.cpp -o test_paper
./test_paper >unit.log
g++ -O2 -std=c++17 -DRX_QUEUE -pthread hpcc_fast.cpp -o hpcc
python3 -u -B agent.py "$HOST"
```

待 `EXPERIMENT_READY` 出现，在交换机另一授权终端进入同一新目录。用 `cpu_link.py` 检查 21/0 对应的 CPU 口，已有载波时不重新启停。需要等待三个 Host 编译完成、显示 LISTEN 后才能执行抓包。所有协调帧仅在指定端口和 CPU 口间转发，使用 EtherType 0x88b5。

```bash
python3 -B -u cpu_link.py
python3 -B -u deploy.py 1 2 3
python3 -B -u wire.py --run
python3 -B -u campaign.py session1
```

首次执行 `wire.py --run` 还会生成 `runs/calibration.json`。若目录中已有该文件，脚本会复用它，因此复测时应使用新目录。回放从 `planned-rounds.csv` 和 `crossing.csv` 选择 645 个编号。只验证一个配对组可用 `python3 -B -u campaign.py session1 1 2 3`。完整运行时再次执行不带编号的命令，会跳过已验收的编号并留下失败尝试。禁止并行启动两份回放。需要中途暂停时创建 `runs/session1/pause`，等待轮次边界停下。再次确认当前程序、三个主机进程和实验窗口未变后，移走该标记再续跑。每个主机进程在长时间无任务后会自动退出。

本次交换机在线的正式目录为 `runs/session1/formal/`。早期调试使用的 `runs/session1/records/` 仅含预试，**不能作为在线正式输入**。下载正式目录时，将其内容放入本地 `runs/session1/records/`，再运行 `python3 -B archive.py pack`。若在新设备直接打包，明确指定正式来源，避免误选目录。

```bash
python3 -B archive.py pack --records runs/session1/formal --raw raw
```

## 独立复核 TCP 标记

待全部在途进程结束、结果取回后，先在交换机端停止三台主机本次计时用的 worker，保持双跳窗口运行。不要停止同组的其他程序。

```bash
python3 -B -c 'from link import Link; link=Link(); print([link.json(i,"stop") for i in (1,2,3)])'
python3 -B deploy.py --probe
```

在三个 Host 的新空目录中运行下面两条命令。先在 H3 确认 `tcpdump` 可用。`HOST` 对应 1、2、3，`PROBE` 为刚才 `deploy.py --probe` 输出的 SHA-256。等三个终端都显示 BOOT 后回交换机下发。

```bash
python3 -B /root/p630-1215/bootstrap.py "$HOST" "$PROBE"
python3 -u -B ce_host.py "$HOST"
```

在交换机上执行以下命令。看到三端 verified 后，等待三端的引导程序退出并进入诊断进程，通常约需两秒。使用不含旧结果的目录，默认结果位于 `evidence/ce/`。

```bash
python3 -B deploy.py --probe 1 2 3
python3 -B -u ce_check.py --run
```

每轮 H1、H2 各发两条 32 MiB 的 TCP 流到 H3。四轮按第一跳 CUBIC、第一跳 DCTCP、第二跳 CUBIC、第二跳 DCTCP 顺序执行。H3 的抓包过滤到本轮三端地址及专用端口，仅保留每帧前 96 字节。每个 `test-*/h3.z` 解压后是 JSON，字段 `capture` 为 pcap 的十六进制，`dump` 为 tcpdump 日志。用以下命令按需在本机提取第 2 轮并回看，离线分析命令 `python3 -B ce_check.py` 直接读取压缩记录。

```bash
python3 -B -c 'import json,sys,zlib; sys.stdout.buffer.write(bytes.fromhex(json.loads(zlib.decompress(sys.stdin.buffer.read()))["capture"]))' < evidence/ce/test-02/h3.z | tcpdump -nr - -vv -c 12
```

## 恢复初始配置

停止最后一组仍在运行的实验进程。若已停止计时 worker 且跳过了独立抓包，只需创建 finish 标记。

```bash
python3 -B -c 'from link import Link; link=Link(); print([link.json(i,"stop") for i in (1,2,3)])'
touch runs/session1/finish
```

等待 `BASELINE_RESTORED`，核对前后两份状态、旧程序的重新启动、CPU 口标志以及三端六方向互通。正常恢复单跳后，初始 TTL 为 64 的 ICMP 回包应为 63。若校验失败，先保留所有日志并检查实际控制器，不能直接再拉起第二个实例。
