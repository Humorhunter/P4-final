> **2026-12-08 最新结果：** [HPCC / CUBIC / DCTCP 性能报告](docs/experiments/2026-12-08-hpcc-performance/README.md)。已完成 100 轮 HPCC（30,040 条流）及三算法各 5 轮双长流测试；原始逐流数据、配置、图表及离线审计脚本均已归档。HPCC 为单跳 INT 用户态实验适配，跨协议结果需遵守报告的比较边界。下文“仅 smoke / 无 HPCC 性能”的说法属于历史状态。

> **2026-12-02 最新交接：** [HANDOFF.md](HANDOFF.md)。P4-101 的 [200 轮报告和证据](docs/experiments/2026-12-02/README.md) 已归档；HPCC 尚无主机闭环。旧平台描述按最新交接与 WORKFLOW 第 10 节区分。

# P4-104 操作手册与基础环境评估

最后核对：2026-11-28

> 当前 P4-101 的实际工作入口、root tmux 操作和 Git 工作区分工以第 10 节为准；前文 P4-104 路径和账号仅作历史记录。

本文记录当前 P4-104 上的 CUBIC 基线拓扑、浏览器端口终端操作、本机 tmux/SSH 使用、P4 构建和加载流程、验证命令、已知问题及后续实验工作。它不包含任何密码、私钥或令牌。

## 1. 当前项目与运行状态

- 远端项目根目录：`/home/huangyt24/p4-final`
- 当前实验模块：`cubic/`
- 交换机：P4-104，Tofino SDE 9.13.0
- 数据面：两个发送端（9/0、9/1）经 Tofino 转发到一个接收端（9/2）
- 当前 P4 程序：`simple_forward`
- CUBIC 由 Linux TCP 栈提供；本项目当前没有重新实现 CUBIC 算法。
- `root@switch` 的本机 tmux `p4` 会话正在前台运行 `./contrl_test`。该控制器初始化 switchd、启用端口并下发表项后进入接收循环。后续会话开始操作前先检查它是否仍运行；不要重复启动第二个控制器，也不要在未计划停机时按 Ctrl+C。
- 本次端点地址、子网路由由 `ip` 命令临时加入，容器或主机重启后需要重新确认/配置。

## 2. P4 平台与浏览器 Port Terminal

P4 Web Server 的首页是 `https://lab.cs.tsinghua.edu.cn/p4/`。P4-104 当前三个已占用端口页的对应关系：

| 浏览器页路径 | 页面标题 | 容器主机名 | 交换机前面板端口 | VLAN |
| --- | --- | --- | --- | --- |
| `/p4/terminal/4/1` | Switch 4 - Port 1 | `P4-104-9/0` | 9/0 | 1401 |
| `/p4/terminal/4/2` | Switch 4 - Port 2 | `P4-104-9/1` | 9/1 | 1402 |
| `/p4/terminal/4/3` | Switch 4 - Port 3 | `P4-104-9/2` | 9/2 | 1403 |

### Agent 浏览器操作

在当前会话共享了对应页面后：

1. 用 `readPage(pageId)` 读取终端文本；不需要截图来检查命令输出。
2. 用 `typeInPage({pageId, text: "命令", submit: true})` 向终端输入并执行命令。
3. 有时终端命令执行结果不会出现在同一次工具返回中；再调用一次 `readPage(pageId)` 查看最终输出。
4. Ctrl+C 等按键用 `typeInPage({pageId, key: "Control+c"})`。只在有意停止前台进程时使用。

共享页面的 `pageId` 每个会话可能不同，应以当前会话提供的页面清单为准，不要把历史 ID 当成永久 ID。相同 URL 可能有重复的可见/隐藏标签页；如果读到的内容与用户当前终端不一致，确认页面标题和主机名，优先使用当前共享的正确页面。

### Port Terminal 注意事项

- 端口容器终端以 root 运行，通常不需要 `sudo`。
- 当前 `eth0` 同时有平台管理地址 `192.168.104.x/24` 和实验数据面地址。只添加实验地址，不要删掉管理地址，以免失去终端管理连接。
- `Back (keep container)` 用于离开页面但保留容器；不要误点 `Delete`。
- `ip addr add` 和 `ip route add` 是运行时配置。容器被删除或重建后不会自动恢复。
- P4 Web Server 首页中的端口分配状态用于确认容器归属；不要申请/删除端口，除非实验计划明确要求。

## 3. Switch SSH 与本机 tmux

### SSH 登录

P4-104 主机的 SSH 地址：

```sh
ssh -p 20004 huangyt24@166.111.238.181
```

当前执行环境的 SSH key 已能以 `huangyt24` 登录；通常不需要输入 SSH 密码。SDE 位于 `/root/bf-sde-9.13.0`，访问 root 所有的 SDE 文件或加载硬件时需要 root 权限。

`sudo -A` 是给非交互命令使用的 askpass 模式；它要求远端配置 `SUDO_ASKPASS` 指向可执行程序。`askpass` 本身不是 shell 命令。在远端没有 askpass helper 时，SSH 自动化中的 `sudo -A` 会失败。交互 SSH shell 中的 `sudo -i` 是另一种方式。不要把密码粘贴到聊天、脚本、命令参数、日志或仓库；需要提权时让用户在受控交互终端中输入。

### 本机 tmux 操作

当前本机 tmux 会话名为 `p4`，其中连接着 `root@switch`。先检查会话和 pane，再输入命令：

```sh
tmux ls
tmux list-panes -a -F '#S:#I.#P #{pane_current_command} #{pane_current_path} #{pane_title}'
tmux capture-pane -pt p4 -S -40
```

向空闲的交互 pane 发送一条命令并读取输出：

```sh
tmux send-keys -t p4:0.0 'pwd; hostname' Enter
sleep 1
tmux capture-pane -pt p4 -S -40
```

`send-keys` 会立即在指定 pane 执行命令，使用前确认目标确实是预期的 `root@switch` shell。不要向 `send-keys` 传密码或其他秘密。

当前 `p4:0.0` 正被长期运行的 `./contrl_test` 占用，不是空闲 shell。不要向它发送普通命令或 Ctrl+C。需要另一个管理 shell 时，在本机新 tmux window 中重新 SSH 登录；如果需要 sudo，让操作者在交互终端的提示中输入。

## 4. 三端数据面地址与路由

地址和主机 MAC：

| 前面板端口 | 数据面地址 | 主机 MAC | 本端网关 |
| --- | --- | --- | --- |
| 9/0 | `192.168.1.2/24` | `02:00:00:03:00:01` | `192.168.1.1` |
| 9/1 | `192.168.2.2/24` | `02:00:00:03:00:02` | `192.168.2.1` |
| 9/2 | `192.168.3.2/24` | `02:00:00:03:00:03` | `192.168.3.1` |

在每个对应的 Port Terminal 中添加 secondary IP：

```sh
# 9/0
ip addr add 192.168.1.2/24 dev eth0

# 9/1
ip addr add 192.168.2.2/24 dev eth0

# 9/2
ip addr add 192.168.3.2/24 dev eth0
```

如提示地址已存在，先用 `ip -br addr show eth0` 检查，不要重复添加或删除已有地址。

当前用显式子网路由保留原管理路由和默认路由：

```sh
# 9/0
ip route add 192.168.2.0/24 via 192.168.1.1 dev eth0
ip route add 192.168.3.0/24 via 192.168.1.1 dev eth0

# 9/1
ip route add 192.168.1.0/24 via 192.168.2.1 dev eth0
ip route add 192.168.3.0/24 via 192.168.2.1 dev eth0

# 9/2
ip route add 192.168.1.0/24 via 192.168.3.1 dev eth0
ip route add 192.168.2.0/24 via 192.168.3.1 dev eth0
```

验证地址和路由：

```sh
ip -br addr show eth0
ip route
```

不要为了实验直接替换默认路由；管理地址是进入容器的控制路径。网关 IP 本身不一定回应 ICMP echo；验证标准是不同数据面端点之间的 ICMP 报文能够经 P4 转发并返回。

## 5. 构建与加载 P4 程序

在 `root@switch` shell 中：

```sh
source ~/bf-sde-9.13.0/set_sde.bash
cd /home/huangyt24/p4-final/cubic
make switch-p4 ctrl-test
```

这会调用 SDE 的 `p4_build.sh` 构建 `switch/simple_forward.p4`，并用 SDE 库编译 C 控制器 `contrl_test`。构建本身不启动控制器。生成的 `cubic/contrl_test` 已被 `.gitignore` 忽略。

启动前先确认没有其他控制器/switchd 正在运行，避免重复初始化硬件：

```sh
pgrep -af 'bf_switchd|contrl_test' || true
```

只有确认没有旧实例后，才在 root shell 中执行一次：

```sh
cd /home/huangyt24/p4-final/cubic
./contrl_test
```

成功启动时应看到：

- `bf_switchd is initialized correctly!`
- `Port 9/0 is enabled successfully!`、`9/1`、`9/2`
- `ti_forward`、`ti_get_port_info`、`ti_ipv4_lpm`、`ti_set_dst_mac` 均显示 programmed successfully
- 最后进入 `upload channel created` 后的接收循环，不再返回 shell prompt

控制器会加载 `simple_forward.conf`、启用 9/0–9/2 并下发静态路由、网关信息和主机 MAC。它当前设计为前台常驻程序；保持 tmux/SSH 会话运行。若端口配置或程序失败，先读取完整错误并确认进程状态，不要直接再启动第二份。

在 `bf_switchd` 尚未启动时直接运行 `bfshell` 曾返回 `connect: Connection refused`，这是没有运行中的 switchd 时的现象。SDE 配置中的 driver shell 被禁用；不要为查询而重启已有控制器。当前已验证可通过 BFRT gRPC 只读查询运行中的 `simple_forward` pipeline。

### BFRT 只读查询与队列映射

交换机本机 `127.0.0.1:50052` 提供 BFRT gRPC。root 管理 shell 可使用 SDE Python client，连接后读取 pipeline 名称并绑定现有 `simple_forward`；绑定现有 pipeline 只用于访问表，不要调用 pipeline 重载或设置接口。每个新 client 使用唯一 `client_id`。不要在运行控制器的 tmux window 0 中执行管理命令。

已验证的表及数据：

- `$PORT` 和 `$PORT_STAT` 以 `$DEV_PORT` 为键；`$PORT` 可读出端口名称、速率和 up 状态，`$PORT_STAT` 可读累计收发帧/字节数。
- `tf1.tm.port.cfg` 以 `dev_port` 为键，可读出 `pg_id`、`pg_port_nr`、队列数及 ingress→egress queue 映射。
- `tf1.tm.queue.map` 和 `tf1.tm.counter.queue` 以 `(pg_id, pg_queue)` 为键。队列表读取必须使用对应 pipe 的 `gc.Target(device_id=0, pipe_id=1)`；默认 target 会查错 pipe，返回找不到表项。
- 当前端口映射为：9/0 (`dev_port=132`) → `pg_id=1`, `pg_port_nr=0`, queues 0–7；9/1 (`133`) → `pg_id=1`, `pg_port_nr=1`, queues 8–15；9/2 (`134`) → `pg_id=1`, `pg_port_nr=2`, queues 16–23。9/2 的队列号 0–7 对应 `(pg_id=1, pg_queue=16–23)`。
- 9/2 状态为 10G、up。现有端口 shaper 的 `max_rate=10003999`、`max_burst_size=9216`，但 `tf1.tm.port.sched_cfg.max_rate_enable=False`；队列 shaper 也未启用。SDE `traffic_mgr_sch_intf.h` 说明非 PPS 的 shaper rate 单位是 kbps、burst 单位是 bytes。因此现有值约为 10 Gbit/s 的默认速率，不代表已限速。
- 当前队列计数是历史累计值：9/2 的 queue 0 (`pg_queue=16`) 曾记录 521 drops 和 24,264 cells watermark，其余 queue 1–7 当前显示为零。端口累计计数同样不是某次 iperf 的增量；每轮实验需在流量前后采样并计算差值。

BFRT 的表/计数器查询本身是只读的。2026-11-28 已按用户确认的 5000 Mbps 目标将 9/2 出口整形设为启用；硬件回读为 `max_rate=5001999` kbps（约 5.002 Gbit/s）、burst 9216 bytes。修改前保存的原值为整形关闭、rate 10003999 kbps、burst 9216 bytes、provisioning `UPPER`；若需恢复原状态，应恢复这些值并关闭 `max_rate_enable`。目前保留 5 Gbit/s 整形供后续实验使用。

### 当前转发表配置

`cubic/ctrl/switch_config.h` 中配置：

- 9/0、9/1、9/2，预期设备端口编号 132、133、134；
- `192.168.1.0/24`、`192.168.2.0/24`、`192.168.3.0/24` 分别转发到 132、133、134；
- 网关 IP 为每个子网的 `.1`，网关 MAC 依次为 `8C:1F:64:69:1F:01`、`...:02`、`...:03`；
- 主机目的 IP 到三个端点 MAC 的静态映射。

其中 9/0→132、9/1→133 有先前平台记录支撑；9/2→134 按连续编号配置。本次三端互 ping 成功，验证了实际转发路径可工作。控制器的 `ti_forward` 二层兜底表仍只列出 132↔133；当前测试的 IPv4 路由走 `ti_ipv4_lpm`，不要据此推断非 IPv4 三端流量已验证。

## 6. 连通性与 CUBIC / iperf3 测试

先在各端检查：

```sh
sysctl -n net.ipv4.tcp_congestion_control
command -v iperf3
```

当前三个端点均报告 `cubic`，并有 `/usr/bin/iperf3`。

### 单发送端基线

在 9/2 接收端前台启动：

```sh
iperf3 -s -B 192.168.3.2
```

在 9/0 或 9/1 发送端绑定数据面源地址运行：

```sh
# 9/0
iperf3 -c 192.168.3.2 -B 192.168.1.2 -t 10 -i 1

# 9/1
iperf3 -c 192.168.3.2 -B 192.168.2.2 -t 10 -i 1
```

完成后在接收端按 Ctrl+C 停止前台服务器。绑定数据面地址很重要，避免误把管理网络流量当成实验结果。

### 两发送端并发

为了避免同一个 iperf3 server 版本对并发测试的限制，可在接收端使用两个端口分别启动 daemon：

```sh
iperf3 -s -B 192.168.3.2 -p 5201 -D --pidfile /tmp/iperf3-5201.pid
iperf3 -s -B 192.168.3.2 -p 5202 -D --pidfile /tmp/iperf3-5202.pid
```

同时从两个发送端运行：

```sh
# 9/0
iperf3 -c 192.168.3.2 -B 192.168.1.2 -p 5201 -t 10 -i 1

# 9/1
iperf3 -c 192.168.3.2 -B 192.168.2.2 -p 5202 -t 10 -i 1
```

测完后检查对应 listener/PID，再用 `kill <具体PID>` 逐个停止并删除这两个明确的 pidfile；不要用 `pkill`/`killall` 或模糊匹配杀进程。运行时验证监听器已停止：

```sh
ss -ltnp | grep ':520' || echo 'iperf listeners stopped'
```

### 已验证结果（初测与重复 CUBIC 单流）

完整记录见 `cubic/CUBIC_BASELINE_2026-11-28.md`。

- 9/0→9/2 单流，10 秒：9.25 Gbit/s。
- 9/1→9/2 单流，10 秒：9.26 Gbit/s。
- 9/0→9/2 五次 10 秒单流：9.29、9.40、9.41、9.38、9.38 Gbit/s，均值 9.37 Gbit/s（样本标准差 0.05）。
- 9/1→9/2 五次 10 秒单流：9.41、9.34、8.86、9.09、9.29 Gbit/s，均值 9.20 Gbit/s（样本标准差 0.22）。
- 两发送端同时传输：9/0 为 4.08 Gbit/s（244 retransmits），9/1 为 5.38 Gbit/s（277 retransmits），合计约 9.46 Gbit/s。
- 三端互相 ping：本次每个方向 2/2 成功、0% 丢包。
- 测试完成后停止接收端 5201 的临时 iperf3 server，并确认没有遗留监听器。

重复值是每个发送端顺序执行五次 10 秒单流测试所得；9/1 的波动较大，应视为初始重复性检查。并发结果和此前初测仍为单轮，所有测量都不足以得出公平性、队列控制或算法优劣结论。当前没有保存交换机队列占用和端口计数器时间序列。

### 5 Gbit/s 共享出口 smoke check

在 9/2 (`dev_port=134`) 启用 port shaper 后，分别运行一次 10 秒 CUBIC 单流和两发送端并发测试。BFRT API 的非 PPS rate 单位是 kbps；请求 5000000 后，硬件回读为 5001999 kbps。原配置是 `max_rate_enable=False`、`max_rate=10003999`、`max_burst_size=9216`；当前 `max_rate_enable=True`，burst 保持 9216 bytes。

| 场景 | 9/0→9/2 | 9/1→9/2 | 合计 |
| --- | ---: | ---: | ---: |
| 单流 10 秒 | 4.71 Gbit/s，97 retransmits | — | 4.71 Gbit/s |
| 两流并发 10 秒 | 2.41 Gbit/s，107 retransmits | 2.30 Gbit/s，72 retransmits | 4.71 Gbit/s |

端口和队列计数是硬件累计值，因此用每轮开始前/结束后的差值记录；9/2 发出字节计数单流增加 6,172,215,615 bytes，并发增加 6,176,000,352 bytes。9/2 queue 0 (`pg_id=1`, `pg_queue=16`) 的累计丢包数单流从 521 到 618（增加 97），并发从 618 到 797（增加 179）；TCP 使用的队列是 queue 0。该队列的 `watermark_cells` 在这些采样点均为历史值 24,264，测试结束时 `usage_cells=0`；queue 1–7 的计数为零。未采集队列占用时间序列，不能把历史 watermark 当作本轮峰值。

iperf 有效吞吐低于 wire-rate shaper 值，两个流合计接近 5 Gbit/s；端口 TX 字节增量也与约 5 Gbit/s 出口上限一致。这验证了共享出口整形实际生效，但每个场景只测了一次 10 秒，尚非重复性或公平性结论。完整计数器起止值见 `cubic/CUBIC_BASELINE_2026-11-28.md`。测试后两个 iperf3 server 监听端口均停止，临时 pidfiles 已由 daemon 清理；原 `./contrl_test` 仍在 PID 9975 运行，未重启。

## 7. Git 与发布

仓库位于 switch 主机的 `/home/huangyt24/p4-final`，Git 管理整个项目；`cubic/` 是一个模块目录。不要在原有 `~/p4-coding-template` 上重置或覆盖文件。

初始仓库曾没有任何 commit，文件暂存在 index 中；构建产物 `cubic/contrl_test` 被忽略。推送前确保：

1. 所需源代码、说明和测量记录均已 `git add`。
2. 设置合理的本地 commit author；优先使用 GitHub 设置页提供的 noreply 地址，不要把私人密码、私钥或令牌写进配置文件或仓库。
3. `origin` 指向 `git@github.com:Humorhunter/P4-final.git`，分支为 `main`。
4. 初始提交后再推送：

```sh
git remote add origin git@github.com:Humorhunter/P4-final.git
git branch -M main
git add -A
git diff --cached --check
git commit -m "Initialize P4 CUBIC baseline"
git push -u origin main
```

若 `origin` 已存在，先检查其 URL，不要重复添加或覆盖未知 remote。若目标仓库已经有提交，先评估历史关系，禁止用 force push 覆盖。

## 8. “基础数据中心环境”完成度评估

### 已完成：可运行的基础拓扑与 CUBIC 数据面基线

项目计划采用单台 Tofino、至少两个独立入口、一个共享出口的单瓶颈场景。本次已建立 9/0、9/1 两个发送端到 9/2 接收端的三端拓扑；P4 IPv4 转发/静态 MAC 表已加载，回程路由可用，双向 ping 与绑定数据面地址的 CUBIC/iperf3 均成功。因此，**如果“基础环境”指最小可运行的两进一出测试床，可以认为已完成**。

### 尚未完成：可用于项目研究结论的完整实验环境

按计划书要求，仍需：

1. **定义和核验可控瓶颈带宽。** 已将 9/2 配置为约 5.002 Gbit/s 的共享出口并验证：单流 4.71 Gbit/s、两流合计 4.71 Gbit/s，端口 TX 计数增量与限速相符。仍需对每种算法/工作负载重复测量并固定该参数。
2. **采集交换机队列和端口数据。** 已确认端口/队列映射并成功读取队列丢包、水位与端口字节累计计数，完成两轮前后差值采样；仍需为正式实验增加队列占用和端口 TX/RX 时间序列。
3. **实现并验证 ECN/DCTCP。** 当前 P4 程序没有基于出口队列的 CE 标记；尚未配置 Linux ECN/DCTCP，也没有通过抓包验证 CE、ECE 和 TCP ECN 协商。
4. **实现 HPCC 闭环。** 尚无 DATA/ACK 用户态协议、INT 采集与回显、发送端负载估计、窗口控制、pacing、超时和恢复逻辑。
5. **完成采样策略和工作负载实验。** Full INT、固定 `N={1,2,4,8,16}`、反馈超时触发策略，以及长流、短流、流加入/退出和 incast 场景尚未实现或运行。
6. **建立可复现实验记录。** 当前基线仅一次短测；计划要求每种配置至少重复五次、短流累计不少于 1000 条，并记录 FCT p50/p95/p99、队列、重传、公平指数、遥测开销和反馈间隔。还需脚本化端点 IP/路由、构建、启动、采集和结果归档。

因此结论是：**基础转发环境、CUBIC 基线和约 5 Gbit/s 受控瓶颈 smoke check 已完成；DCTCP/ECN、HPCC/INT、连续队列遥测与正式统计实验仍未完成。** 本拓扑是项目计划中的单交换机研究测试床，不需要为了满足该计划额外扩展成多交换机 Clos 网络。

## 9. 当前已知注意事项

- C 控制器使用 SDE 9.13.0 编译成功，但 `bf_rt_table_from_name_get` 的表句柄参数有 `-Wincompatible-pointer-types` 告警；运行时本次成功初始化并写入所有表。修复前需核对 SDE 头文件签名并做回归测试。
- 网关 `.1` 地址不回应 ping 不等同于转发失败；应以不同子网端点互通、抓包和硬件 counters 综合验证。
- `simple_forward` 当前静态 MAC 表只含三台主机，添加新端点或更改 MAC/IP 后必须同步修改并重建控制器/流水线。
- `ip addr add` 与 `ip route add` 不持久；容器重启后要重新配置。
- CUBIC 吞吐受主机、TCP 栈、SDE/端口配置及平台共享负载影响；比较算法时必须固定拓扑、瓶颈速率、测试时长和负载，并重复测量。
- 所有密码、私钥和 token 只允许通过安全交互方式输入；不要复制到聊天、tmux 命令、文档或 Git。

## 10. P4-101 当前操作流程与工作区分工

本节是当前 P4-101 操作入口的权威说明。项目工作空间仅有下列两个 switch 目录；所有文件查看、编辑、构建和 Git 操作都通过 tmux 中连接 switch 的 SSH pane 完成。本机仅作 tmux SSH 终端，不作为工作区；禁止在本机创建、编辑、构建或运行项目副本。前文其他本机路径均为历史记录。

### 工作区

- **共享活动/编译工作区：** `root@switch:/home/cx-li23/p4-final/`。通过 tmux 内连接 switch 的 SSH pane 访问；源码、构建产物和活动交接记录位于此处。
- **Git 工作区：** `root@switch:/home/hyt24/P4-final/`。唯一包含 `.git` 的项目工作区；源码版本管理、提交和推送仅在此目录操作，remote 为 `git@github.com:Humorhunter/P4-final.git`。
- **权限边界：** 需要 root 时由用户在 tmux SSH pane 中执行 `sudo -i` 并提供已授权的 root shell。助手不得执行或尝试 `sudo`，不得索要密码；权限不足时暂停并请用户切换 pane。
- 不使用本机 clone、worktree 或 staging 目录，不创建第三个项目工作区。需要同步时只在上述两个 switch 目录之间传递经核验的文件；临时传输文件应立即清理。
- 不访问 Host 的网页 Port Terminal，除非之后重新明确开放并安排 Host 验证。

### 操作 root tmux

在现有 tmux 会话中检查 SSH pane；窗口编号可能改变，必须根据远端当前目录、提示符和账户确认目标 pane：

```sh
tmux ls
tmux list-panes -a -F '#S:#I.#P #{pane_current_command} #{pane_current_path} #{pane_title}'
tmux capture-pane -pt '<session>:<window>.<pane>' -S -60
```

使用 `tmux send-keys -t '<session>:<window>.<pane>' '<command>' C-m` 前，先 capture-pane 确认该 pane 是连接到 switch 的 SSH shell、远端路径属于上述两个工作区之一且权限合适。不得自行运行 `sudo -i`；需要 root 时先让用户切换到 root pane。不要向控制器前台 pane 输入 shell 命令，也不要随手发送 Ctrl+C。执行后再次 capture-pane 检查完整结果。

### HPCC 编译与运行边界

确认目标 pane 位于共享活动工作区。若所用命令需要 root，先由用户在该 pane 中完成 `sudo -i`；然后执行：

```sh
cd /home/cx-li23/p4-final/hpcc
make switch-p4 ctrl-test
```

以上只编译 P4 和控制器；`switch-p4` 产物在 SDE build tree，不会自动加载，`ctrl-test` 只生成 `hpcc_ctrl`、不会运行。加载前必须再次核验 `pgrep -af 'bf_switchd|contrl_test'`，取得明确授权，并遵循流水线切换/恢复步骤。HPCC shaping 时还必须把 `ti_hpcc_port_capacity` 更新为有效 shaping rate 的 bytes/s；默认值仅为未整形 10 Gbit/s。

本轮确认的 DATA/ACK 与 INT 字段见 `docs/HPCC_WIRE_FORMAT.md`。P4-101 的 root tmux 工作目录、编译结果及是否加载都要在 handoff 中记录；Host 收发、checksum 抓包、真实队列遥测和 HPCC 算法闭环未验证前，不称为硬件 HPCC 测试完成。

### 同步到 Git 工作区

分别在两个对应的 tmux SSH pane 中检查工作区状态；只将审核过的文件从共享活动目录同步到 Git 工作区，不覆盖未知改动。Git 检查在 `/home/hyt24/P4-final` 的远端 SSH pane 内执行：

```sh
cd /home/hyt24/P4-final
git status --short --branch
git diff --check
git diff --stat
```

只有用户明确要求时才 commit/push；禁止 force push。提交前确认只包含预期改动。同步和验证完成后清理 switch 上的临时传输文件；不创建或保留本机 staging 副本，也不删除两个项目工作区、SDE build tree 或实验记录。


## 11. 2026-12-07 HPCC/INT closed-loop validation

This entry supersedes the earlier statements that HPCC was not loaded or that host closure had not been verified; those statements describe the state before this validation.

- The checksum-engine implementation compiled with SDE 9.13.0 and was loaded from `hpcc_int.conf`. The installed `tofino.bin` was timestamped 2026-12-07 04:10:33. The running controller is `./hpcc_ctrl` PID 61912, listening on TCP 9999. The prior ECN `./contrl_test` process (PID 60342) is stopped; no second controller was found.
- H1 to H3 flow 3003 delivered 1,200 bytes with SHA-256 `01dcf3012844ddd81724a2ade478b802307b0ab3246980e58c10bb0d46beff78` and zero retransmissions. The captured DATA UDP checksum was valid and the INT one's-complement folded sum was `0xffff`.
- Flow 3004 delivered 1,048,576 bytes. H1 reported 1.389422 s and 182 retransmissions. H3 receiver completed with SHA-256 `d60c067c072bda6aaba5d54b8ca210bc6a227e55f5236787c07fbf74d11b2873`.
- H3 capture contained 1,930 frames: 1,056 DATA and 874 ACK; 874 unique DATA sequence numbers, matching the sender's 182 retransmissions. Tcpdump reported 0 packets dropped by the kernel. Offline verification of every DATA frame found 0 invalid INT checksums and 0 invalid DATA UDP checksums.
- H3's outbound ACK frames are reported by its local capture as `bad udp cksum` (874 frames), while the sender completed successfully. This is consistent with host TX checksum offload but is not conclusive; capture ACKs on H1 ingress if that distinction matters.
- Evidence: H3 container directory `/root/p4-final/hpcc-closed-loop-2026-12-07/` (`h3-checksum-engine-02-*`, `h3-hpcc-1m-*`); switch controller/build logs are in the same-named switch evidence directory.

This confirms the single-hop DATA/ACK host loop and checksum compensation for DATA packets. It is not a performance result: the 1 MiB flow had 182 retransmissions, and this test does not characterize multi-flow congestion response, queue telemetry accuracy, or steady-state HPCC control. Do not describe those as validated. Current switch state is HPCC; check the live controller before any further pipeline change. No commit or push was made.
