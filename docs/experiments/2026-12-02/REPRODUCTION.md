# 复现与接手

先核对资源归属、控制器 PID、主机地址、网卡、整形与最新代码，不直接复用历史 PID。仅 P4-101。本文不授权后来接手者擅自启动实验。

## 离线重算（无需交换机）

在本结果目录运行：

```bash
sha256sum -c SHA256SUMS
tar -xzf switch-symmetric.tgz
tar -xzf switch-asymmetric.tgz
python3 source/matrix_analyze.py .
python3 source/matrix_queue_analyze.py .
python3 source/matrix_plot.py .
python3 source/matrix_queue_plot.py .
```

后两条需要 numpy/matplotlib。前两条仅标准库。`matrix_analyze.py` 会核对三端记录、所有计划 SHA-256、每条流唯一性与数量，再生成 CSV；不会接触硬件。硬件 drop 只按整块解释，`queue-runs.csv` 中的短窗口计数不能归因给算法。

## 真机重复的新目录

本轮实现保存在 switch 活动仓库 `scripts/matrix_*.py`；Git 对应本目录 `source/`，整形依赖、`topologies/three-host.json` 和 `workloads/hpcc/` 四份 CDF 已随附。被测源码见 `tested-source/README.md`。各 Host 新建独立目录，复制 `matrix_tcp.py`、`matrix_campaign.py`、`matrix_generate.py`、`matrix_add_background.py`、`matrix_export.py`，并复制四份原始 CDF 到 `cdf/`。

```bash
python3 matrix_generate.py --cdf cdf --out plans
python3 matrix_add_background.py
# 三端分别替换 h1/h2/h3：
python3 matrix_campaign.py serve --host h1 > servers.log 2>&1 &
echo $! > servers.pid
```

确认三端 IP 的 5500/5501 均已监听。按仓库 `switch_topology.py` 的备份/回读流程应用 `symmetric-2g`，然后运行采集：

```bash
python3 scripts/matrix_collect.py --client-id <未占用ID> --seconds 1340 --out <新结果目录>/matrix-symmetric
```

三个 Host 使用同一未来时刻（至少提前 30 秒）运行：

```bash
python3 matrix_campaign.py run --host h1 --profile symmetric-2g --start <Unix-epoch>
```

三个执行器都完成后，等采集器退出，再应用 `asymmetric`（备份不能覆盖），启动新的 380 秒采集。三个 Host 同一未来时刻运行：

```bash
python3 matrix_campaign.py run --host h1 --profile asymmetric --start <Unix-epoch>
```

200 轮全部完成后停止本轮接收管理器（使用本轮保存的 PID），各端执行 `matrix_export.py --host h1/h2/h3`。校验 errors=0，按 `matrix_transfer.py` 的固定文件汇总或其它已授权文件传输方式取回。恢复最初整形快照并回读。不要在 BFRT 采集客户端仍绑定时同时 apply/restore。

## 本次原始归档位置

三个 Host 都保留 `/root/p4-final/matrix-2026-12-02/` 的原始逐流 JSON、收包日志、实际 TCP_INFO/TCP_CC_INFO、计划与命令输出；还分别归档至：

- H1：`/root/p4-final/matrix-evidence-h1-2026-12-02.tgz`
- H2：`/root/p4-final/matrix-evidence-h2-2026-12-02.tgz`
- H3：`/root/p4-final/matrix-evidence-h3-2026-12-02.tgz`

三个归档的 SHA-256 分别见 `h1-raw-archive.txt`、`h2-raw-archive.txt`、`h3-raw-archive.txt`。本地三份 `*-verified-results.json.gz` 是逐流指标与原始文件哈希的紧凑副本，不伪称包含全部原始 TCP_INFO 字节；完整原始字节在上述 Host 归档中。硬件全部原始记录已取回本地。

最终现场：Host 测试/临时汇总服务全停，tcp_ecn=2；交换机整形恢复关闭，ECN 控制器 PID 36697 留运行。HPCC 未加载。后续使用前再次核验实时状态。

## 整形与恢复命令模板

以下为下次获准实验时使用，本次同步未执行。交换机活动目录需使用 SDE Python 环境；新目录不得覆盖历史记录，client ID 选未占用值。

```bash
python3 scripts/switch_topology.py --client-id <ID> snapshot
python3 scripts/switch_topology.py --client-id <ID> apply --profile symmetric-2g --backup <新目录>/before.json
# 对称块结束且采集器退出后，保存另一份切换前态：
python3 scripts/switch_topology.py --client-id <ID> apply --profile asymmetric --backup <新目录>/before-asymmetric.json
# 实验完成或中途退出，恢复最初快照，而非第二份快照：
python3 scripts/switch_topology.py --client-id <ID> restore --backup <新目录>/before.json
```

在 Git 证据目录使用上述脚本时，将 `scripts/` 替换为 `source/`，默认配置会定位同目录的 `topologies/three-host.json`。每次新建 Host 运行目录；旧日志以排他模式创建，不能复用。`matrix_add_background.py` 对新计划只能执行一次。精确重放也可直接把归档 `matrix-plans/` 复制为三个 Host 新目录的 `plans/`，不用再生成或追加背景流。

Git 包含完整硬件采集、逐流紧凑指标与计划，不含 Host 全部 TCP_INFO 原始字节；后者仍在三端归档。离线重算会覆盖生成的 CSV/JSON，应先检查 SHA256SUMS，再在个人结果副本中分析并保留原归档。
