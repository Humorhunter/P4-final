# P4-101 与 P4-106 双机双跳交接

**截至 2026-12-15 北京时间，双机尚未打通。** 101 已验证端口、临时路由、双槽探测和 ACK。106 的第二跳程序已在该机编译、链接并核对配置，尚未加载。现有结果只能支持 101 单跳结论。

## 目标与资源

```text
H1 192.168.1.2 ─ 132 ┐
                      P4-101 ─ 135 ─ [待确认的双向数据链路] ─ P4-106 ─ B 192.168.106.2
H2 192.168.2.2 ─ 133 ┘                不经端点再发包
原 H3 192.168.3.2 ─ 134  保留作单跳对照
```

| 位置 | 已验证事实 | 尚需确认 |
|---|---|---|
| 101 | SDE 9.13.0，现有 hpcc_int。9/0、9/1、9/2 对应 dev 132、133、134。9/3 对应 135。 | 9/3 与本机 H4 在 VLAN 1104 互通。需由平台提供此口到 106 的双向链路，或按实际互联口调整实现。 |
| 106 | SDE 9.4.0。板载映射表 1/0、2/0 分别是 dev 132、133。前两个接口检测到 10G DAC。 | 页面显示的 9/0、9/1 是平台标签。两个 DAC 的对端和两个容器的实际映射均需核实。 |
| 106 容器 | A 为 192.168.106.1，B 为 192.168.106.2，VLAN 1601、1602。B 的 MAC 为 02:00:00:05:00:02。 | A 所在端口要接收来自 101 的原始帧。B 所在端口要能收到第二跳转发的报文。 |
| 启动权限 | 101 可通过既有管理会话访问 BFRT。106 普通账号能编译。 | 106 需要已授权的管理会话完成 DMA 初始化。原有测试进程已退出，没有可复用控制器。 |

106 原生驱动识别到 ASIC 后返回 [must run sudo for DMA allocation](evidence/106-native-excerpt.txt)。[平台说明](https://lab.cs.tsinghua.edu.cn/router/doc/p4/platform/)明确同一宿主机网卡上各容器的流量相互隔离。两个容器选同一块网卡无法建立跨机链路。所需网络条件是直连线或平台明确配置的、允许实验以太网帧双向透传的专用二层连接。需确认两端均为 10G、无 FEC、进入 ASIC 时没有 VLAN 标签。管理口 SSH 可达不说明前面板互通。

## 已完成的实测

| 路径 | 收发结果 | 独立证据 |
|---|---|---|
| 101 H1 到原 H3 | 8 组原始帧的 SHA-256 匹配。TTL 64 降至 63，槽 1 的 dev 为 134，每包计数递增 1362 B，槽 2 保持全零。 | [初始抓包摘录](evidence/101.tsv) |
| 101 H1 与 H3 | 8 组 DATA 与 ACK，两个方向到达时 TTL 都是 63，ACK 原样带回槽位。 | [H1](evidence/first-h1.jsonl)、[H3](evidence/first-h3.jsonl) |
| 101 H1 与临时 H4 | 8 组 DATA 与 ACK，槽 1 为 dev 135，槽 2 全零，两个方向 TTL 63。 | [H1](evidence/spare-h1.jsonl)、[H4](evidence/spare-h4.jsonl)、[临时路由及撤回](evidence/101-host4-route.txt) |
| 101 H2 与临时 H4 | 8 组 DATA 与 ACK。135 口 TX 增加 8、RX 增加 9。硬件总数包含其他帧。 | [逐包 INT](evidence/h2-int.txt)、[两端摘要核验](verify.py)、[端口统计和撤回](evidence/101-host4-h2-route.txt) |

H4 使用 192.168.101.4。脚本仅对当时空闲的 135 添加端口、端口信息、目标 MAC 和 /32 路由。临时项按逆序撤回，101 原有三个端口保持 UP，未替换原控制器。默认自协商未能稳定复现起链，单独在 9/3 关闭自协商后成功。

**专门的跨机对照**在 101 H1 抓取发往 192.168.1.2 的 UDP，源端口 50105，目的端口 50104，每帧 74 B。101 H4 在前后各发 3 包，106 A、B 在中间各发 3 包。H1 收到 H4 的 6 包，106 两组均未收到，tcpdump 报告 6 packets captured、0 packets dropped by kernel。[收发记录](evidence/port-probes.tsv)按终端输出整理，[135 口统计](evidence/101-port135.txt)来自 BFRT。106 当时未启动数据面，这一观察只说明当前路径未通，不能推断不存在任何物理连线。

旧实验的 106 单 ASIC 回流、软件队列及合成反馈均不计入双机结果。不能用现有数据比较三种算法的双跳 FCT、吞吐或公平性。

## 复核现有证据

从 Git 仓库的本目录或 101 上的 `/home/cx-li23/p4-final/docs/experiments/2026-12-14-physical-twohop` 执行。106 的副本在 `/home/cx-li23/p4-106-init/physical`，该机使用旧版系统，Python 测试建议在 101 或本机运行。脚本需要 Python 3.8 及以上。

```bash
sha256sum -c SHA256SUMS
python3 -B verify.py
python3 -B test_physical.py -v
```

四份 JSONL 的 tx 为端点交给原始套接字的帧，rx 为实际收到的帧，不含 FCS。H2 批次在容器内比对两份完整日志，另以实测第一槽和原始 SHA-256 紧凑归档。verify.py 从确定的包格式和样本重建该批次，匹配两端实测哈希。test_physical.py 的合成帧仅用于自动测试。时间戳按每台设备的本地时钟独立求差。

## 后续双机运行

以下步骤以确认 101 dev 135 到 106 dev 132，106 dev 133 到 B 为例。**该接线尚未确认**。若两口方向恰好反向，将命令中的上游 132 与下游 133 对调。若端口、VLAN 封装、B 地址或 MAC 有变更，先调整代码和检查条件。不要用 101 H4 的单跳地址冒充 B。

### 1. 检查 106

工作目录为 `/home/cx-li23/p4-106-init/physical`。以下普通账号操作已实测。[构建哈希](evidence/build106.sha256)和[下表预览](evidence/plan106.txt)可核对。

```bash
bash run106.sh build
bash run106.sh check
bash run106.sh plan 132 8c1f64691f04 020000050002
```

[second106.p4](second106.p4) 只经过一次流水线，按入口、源 IP 和目的 IP 匹配正反向路径。TTL 递减并重算 IPv4 校验和。HPCC v1 DATA 保留 ID 1 的槽，写入 ID 2、出口、队列、累计字节、时间戳、容量及独立校验和补偿。ACK 保留两槽。[link106.c](link106.c) 只使用前两个已核实编号的 10G 端口。

确认独占使用、接线和授权后，下一条命令才可在 106 管理会话执行。它会冷启动 ASIC，当前没有执行。退出后端口撤回，已加载的流水线仍可能保留到下次加载。

```bash
bash run106.sh cold 132 8c1f64691f04 020000050002
```

记录实际 run 目录。看到 LINKS_UP 后有约 600 秒测试窗口，控制器每两秒输出端口统计。若发现设备已有控制器、未获管理权限、链路不稳定或回环开启，停止本次测试。保留完整 link.log。

### 2. 启用 101 的临时路径

101 保持现有 hpcc_int。进入 `/home/cx-li23/p4-final/docs/experiments/2026-12-14-physical-twohop`，先只读检查。以下带确认参数的命令仅适用于已确认的物理互联，使用全新日志名。独立的 H4 控制实验可用 `--host4-only` 取代 `--link-confirmed --second-ingress 132`，端点同时改用 `--first-spare`。

```bash
python3 -B spare101.py --fixed-10g
set -o pipefail
python3 -B spare101.py --test-spare --fixed-10g --link-confirmed --second-ingress 132 --seconds 180 | tee route-101.txt
```

等 TEMPORARY_ROUTING_READY 192.168.106.2 后启动探测。若 135 已被其他任务使用，脚本拒绝添加。退出时复核三个 restored 和 RESTORED [132, 133, 134]，异常断电或强杀后需重新核对真实表项。

### 3. 同批原始帧与回显

由 B 先启动 recv，H1 再启动 send。每批使用新的非零 64 位 token，替换下例数值。H2 复测时两端改用 `--src 2` 和新文件名。两个端点均需有原始套接字权限且 UDP 50000 空闲。程序只在 eth0 发有限数量的帧，无需改路由。H1、H2 到达 B 的数据包应带 135 和 133 两个出口记录，TTL 62。ACK 回源同样应为 TTL 62。

```bash
# B
python3 -B probe.py recv b.jsonl --src 1 --down 133 --token 0x10110601
# H1
python3 -B probe.py send a.jsonl --src 1 --down 133 --token 0x10110601
```

把两份 JSONL、101 的输出与 106 的完整 link.log 保存到同一批次。待两端控制程序正常收尾后执行。

```bash
python3 -B audit.py --src 1 --down 133 --token 0x10110601 a.jsonl b.jsonl route-101.txt link.log
```

[验收脚本](audit.py)检查 8 组 DATA、ACK 的源目的、序号、载荷、TTL、IPv4 和 UDP 校验、槽位顺序与逐跳计数，再检查 101 和 106 端口计数、路由方向与清理记录。总计数可能包含背景流量，须额外核对实际链路和日志采集批次。两台设备的时间戳不可直接相减。

## 性能程序的边界

[hpcc_physical.cpp](hpcc_physical.cpp) 适配现有 101 的 v1 双槽布局和 106 B 地址，发送端按两跳利用率的最大值更新窗口。仅用于 H1、H2 到 B 的 fan-in。旧 v2 主机程序不能直接用于 101。端口级容量按未整形 10G 处理。主机程序用普通 UDP 套接字，正式回放前还需在 B 验证返回路由和静态邻居，校准 RTT、cell 大小与端口整形。当前 101 的 hpcc_int 没有 TCP CE 标记，DCTCP 两跳比较前还需处理第一跳标记。不得直接替换共享控制器。

[离线测试](feedback_test.cpp) 在 20 份原始 fan-in 清单上分别验证两种下游端口。按清单去重后共 6000 条流、2846794856 字节、2375820 个分段，覆盖反馈迁移、回绕、重复、过期、错误版本及端口。[输入哈希与测试结果](evidence/synthetic-codec.csv)中遥测为合成值，未按原计划时刻上网发流。101 上已用原始 WebSearch seed 11 清单复测 300 条流。

```bash
g++ -std=c++17 -O2 feedback_test.cpp -o /tmp/p4-physical-feedback
/tmp/p4-physical-feedback /home/cx-li23/p4-final/benchmarks/2026-12-08-fix/bundle/plans/fanin-WebSearch-11.tsv 133
```
