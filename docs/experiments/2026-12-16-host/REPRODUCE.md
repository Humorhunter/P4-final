# 复核和复现

## 先看原始记录

在本目录运行。上级的 `2026-12-15-twohop-630` 提供输入清单、验收逻辑和分包程序。离线分析不需要交换机、sudo 或 SDE。需 Python 3.9 及以上，画图另需 matplotlib。保留现有的 analysis 目录时，建议输出到 runs/check 下。

```bash
shasum -a 256 -c SHA256SUMS
python3 -B prepare.py
python3 -B verify.py
python3 -B ../2026-12-15-twohop-630/archive.py unpack --raw raw --records runs/session1/records
python3 -B ../2026-12-15-twohop-630/archive.py unpack --raw raw-rx --records runs/session-rx/records
python3 -B analyze.py --out runs/check/main
python3 -B paired.py --folder runs/check/main
python3 -B recovery.py --folder runs/check/main
python3 -B analyze.py --receive --out runs/check/rx
python3 -B paired.py --receive --folder runs/check/rx
python3 -B recovery.py --receive --folder runs/check/rx
python3 -B ../2026-12-15-twohop-630/archive.py unpack --raw raw-validation --records runs/session-validation/records
python3 -B analyze.py --validation --out runs/check/validation
python3 -B paired.py --validation --folder runs/check/validation
python3 -B recovery.py --validation --folder runs/check/validation
python3 -B breakdown.py --folder runs/check/validation
python3 -B figures.py --validation --folder runs/check/validation --out runs/check/figures
python3 -B figures.py --folder runs/check/main --out runs/check/figures
python3 -B figures.py --receive --folder runs/check/rx --out runs/check/figures
```

三个阶段均按相同顺序生成 210 组配对。每一组包含相同 SHA-256 清单、场景、分布、seed 和瓶颈位置下的三个实现。第一批对比原版 HPCC、批量版和 DCTCP。第二批用批量版作同期对照，比较短时轮询和独立接收线程。第三批直接对照原版 HPCC、独立接收版和 DCTCP。每组实现顺序继承此前清单的随机排列。编号在三批中会复用，须同时记录批次和编号。先行验证只运行选出的整组，正式续跑跳过已通过的编号。

每个成功目录至少有 `ok.json`、`meta.json`、`meter.z` 和三份主机记录 `h1.z` 至 `h3.z`。后者为 zlib 压缩的 JSON，含命令行、CPU、UDP 计数、日志以及各流的原始 CSV 或 TCP 结果。下例只查看一轮内容。

```bash
python3 -c 'from pathlib import Path; import json,zlib; a=json.loads(zlib.decompress(next(Path("runs/session1/records").glob("r121-*/h3.z")).read_bytes())); print(a["meta"]["command"],a["meta"]["cpu"],a["files"]["run.log"])'
```

## 编译与测试

源码与 2026 年 12 月 15 日归档提交 `38855f77ddd65f23fc3d59636e6d2e97cb912849` 配合使用。相邻目录里如果有后续的演示改动，`prepare.py` 从 Git 取原对象，按旧 SHA256SUMS 校验。共享目录没有 Git 时可将 `P630_REPO` 指向包含该提交的仓库。已存在的依赖若和期望内容不同，脚本拒绝覆盖。在全新目录中使用 `--switch` 生成本地编译依赖，不启动测试。

```bash
python3 -B prepare.py --switch
g++ -O2 -std=c++17 test_fast.cpp -o runs/test-fast
runs/test-fast
g++ -O2 -std=c++17 -pthread test_receive.cpp -o runs/test-receive
timeout 10 runs/test-receive
g++ -O2 -std=c++17 hpcc_fast.cpp -o runs/hpcc_fast
g++ -O2 -std=c++17 -DRX_SPIN hpcc_fast.cpp -o runs/hpcc_spin
g++ -O2 -std=c++17 -DRX_QUEUE -pthread hpcc_fast.cpp -o runs/hpcc_queue
```

以上使用 Linux 的 recvmmsg、sendmmsg 和套接字接口。基线程序以 `#include "hpcc_630.cpp"` 复用，不改控制律、固定包长或超时算法。独立接收线程仅在该主机要接收 DATA 时创建。它有最多 256 个批次，每批最多 16 个包，发送 ACK 之后才允许生产者复用该批次。主线程保留完整的数据校验、选择性确认、顺序重组、重传和窗口状态。另一种实现只在收到包后的 50 微秒内继续轮询，不给传输结束后的两秒等待增加同样的忙轮询。

## 在 P4-101 复测

这是对独占、空闲、已分配设备的操作说明。当前运行窗口和原始结果留作记录，复测使用新目录或新的运行名。交换机仍为单机内部回流，两次转发共用一片 ASIC。没有申请第二台机器，没有调整系统级缓冲区限制。

1. 按上个目录的 [REPRODUCE.md](../2026-12-15-twohop-630/REPRODUCE.md) 核对 P4-101、三个容器、原 hpcc_int 控制器、内部端口及已校验的 .build。记录 PID、固定启动路径、接口、表和整形。原命令由实际运行者和设备状态决定，不能复用报告中的历史 PID。
2. 先执行 `python3 -B control.py baseline runs/precheck.json --idle`，再在有界的 `window.py` 窗口内启动同一 perf630 构建。用上次的 bootstrap.py 和独立空目录接收对应批次实验包。各 Host 的 ID 依次为 1、2、3。部署先不带 Host 参数打印本次包摘要，三端按该摘要接收，随后带参数 `1 2 3` 分发。核对终端是否仍处在正确目录。
3. 第一批使用 `python3 -B deploy.py` 的包。分别将 hpcc_630.cpp 和包内 hpcc_fast.cpp 编译为 hpcc、hpcc_fast，选项均为 `-O2 -std=c++17`。每个 Host 执行 `python3 -u -B worker.py HOST_ID`。执行 `python3 -B smoke.py runs/smoke` 注入固定的 DATA 与 ACK 软件丢弃。再执行 `python3 -u -B campaign.py session1`。核对成功编号、失败编号和所有结果的校验和，单独重试未通过的编号。
4. 三端首批程序全部空闲后发送各自的 stop，等它们退出。第二批使用 `python3 -B deploy.py --receive`。包中的 hpcc_fast.cpp 与第一批逐字相同。把它编译为 hpcc_fast。另将包中的 hpcc_rx.cpp 分别用 `-DRX_SPIN` 和 `-DRX_QUEUE -pthread` 编译为 hpcc_spin 和 hpcc_queue。工作程序以相同方式启动。交换机执行 `python3 -B smoke.py runs/smoke-rx --receive`，然后运行 `python3 -u -B receive_stage.py`。第二阶段使用独立的 records，和第一批共用硬件锁与结束标记。禁止两批同时发包。
5. 第二批全部验收并退出后，第三批使用 `python3 -B deploy.py --validation` 的包。分别编译 `g++ -O2 -std=c++17 hpcc_630.cpp -o hpcc` 和 `g++ -O2 -std=c++17 -DRX_QUEUE -pthread hpcc_rx.cpp -o hpcc_queue`，使用该包内的 worker.py。先运行 `python3 -B smoke.py runs/smoke-validation --validation`，再运行 `python3 -u -B receive_stage.py --validation`。核对三台主机和先前批次相应程序的 SHA-256。每个阶段如有失败，原命令重跑仅会补做缺少 ok.json 的编号。
6. 取回所有记录后，停止三个实验 worker，通知窗口结束。核对原控制器、两份完整快照、CPU 口链路以及三端六方向的 TTL。原始记录可用同一 archive.py 的 pack 命令按场景分包。不要把包含运行时二进制、驱动日志的整个 runs 目录加入 Git。

`evidence/worker-stage1.z` 至 `evidence/worker-stage3.z` 是实际传输的源码和清单包，按文件名组成 JSON 并以 zlib 压缩。第一批的 worker.py 和发送程序以首个包为准。本目录顶层的 worker.py 对应第二批，validation_worker.py 为第三批部署的 worker.py，hpcc_fast.cpp 包含后加的收包选项。若需精确核对第一次上机的代码，可将三个包解到新目录后逐文件比对。
