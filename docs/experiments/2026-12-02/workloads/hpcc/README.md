# HPCC 作者公开流大小分布

获取日期：2026-11-29。上游固定提交：`9f4be2a9ead8a90e8bf732c66bd758c00e58e5be`。

来源：[作者仓库 traffic_gen](https://github.com/alibaba-edu/High-Precision-Congestion-Control/tree/9f4be2a9ead8a90e8bf732c66bd758c00e58e5be/traffic_gen)。四个 `.txt` 文件按原始字节保存，没有修改；每个文件的下载地址与 SHA-256 在 [manifest.json](manifest.json)。未复制或运行上游生成器。

这些是公开的**流大小 CDF**，不是原始网络抓包、完整业务 trace 或网页内容数据。使用时引用 HPCC 作者资料并写明“基于公开流大小分布生成的合成工作负载”。

## 文件选择

| 文件 | 上游描述 | 建议 |
| --- | --- | --- |
| `WebSearch_distribution.txt` | HPCC 论文采用的 WebSearch 分布 | 第一主工作负载 |
| `FbHdp_distribution.txt` | HPCC 论文采用的 FB Hadoop 分布 | 第二主工作负载 |
| `AliStorage2019.txt` | 作者公开的 2019 年阿里生产分布式存储系统分布 | 补充存储场景 |
| `GoogleRPC2008.txt` | 作者提供的 2008 年以前 Google RPC 大小分布 | 可选小消息负载 |

上游归属说明见[原始 README](https://github.com/alibaba-edu/High-Precision-Congestion-Control/blob/9f4be2a9ead8a90e8bf732c66bd758c00e58e5be/traffic_gen/README.md)。文件名的年代不能当成当前生产业务分布，也不能由流大小 CDF 推断原来的到达过程、路径或请求依赖。

## 格式与抽样规则

每行两列：`size_bytes cumulative_percent`。例如 WebSearch 的 `10000 15` 表示累计分布在 10000 bytes 处为 15%，不是这行独立占 15% 且只能产生 10000-byte 流。

上游 `custom_rand.py` 采用分段线性插值：取均匀随机百分位 u，找到相邻两点 `(s0,p0)`、`(s1,p1)`，计算：

```text
s = s0 + (s1 - s0) * (u - p0) / (p1 - p0)
size_bytes = max(1, floor(s))
```

因此大小不是只从文件中列出的节点选择。`0 0` 是插值起点；原生成器把非正整数大小钳位到 1 byte。后续实现须记录 seed 并对经验 CDF 做校验。

## 分布统计（按上述连续插值，尚未取整/钳位）

| 分布 | 点数 | 平均 bytes | p50 bytes | p99 bytes | 最大端点 bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| WebSearch | 12 | 1,711,250 | 73,076.92 | 23,333,333.33 | 30,000,000 |
| FB Hadoop | 20 | 120,420.75 | 700 | 2,000,000 | 10,000,000 |
| AliStorage2019 | 9 | 40,869.80 | 6,339.67 | 1,293,927.13 | 2,000,000 |
| GoogleRPC2008 | 843 | 2,891.62 | 256.97 | 30,614.34 | 15,158,197 |

平均值按每个概率区间中的大小线性变化积分计算，与上游 `getAvg()` 一致。文件单位为 bytes；本表不把十进制 1000 B 称为 KiB。

FB Hadoop 等有大量可在一个数据包内完成的小流。它们可能在收到第一轮 INT 反馈前已经发完，因此不仅要看总体 p99，还要按大小分组，分析收益来自自身控制还是背景长流降低了排队。

## 如何使用

1. 从固定 CDF 生成流大小；另行指定路径矩阵、到达模型、负载和随机种子。
2. 输出统一 workload manifest，供 Linux CUBIC/DCTCP 和 HPCC 执行器使用。
3. 同一轮不同算法使用相同 manifest；多轮使用不同 seed。记录计划与实际开始时间。
4. 按实际瓶颈容量计算 offered load，不能照搬作者的 320-host/100G 示例到我们的三端/5G 拓扑。
5. 内容在内存生成，保留大小长尾并设置明确 drain/超时规则；不要静默删除大流或未完成流。

实现顺序、负载公式和拓扑见 [设计方案](../../docs/TOPOLOGY_WORKLOAD_PLAN.md)。当前只下载和验证分布文件，尚未实现生成器或运行这类线上工作负载。

## 来源与复现

- [HPCC 论文](https://liyuliang001.github.io/publications/hpcc.pdf)
- [traffic_gen.py](https://github.com/alibaba-edu/High-Precision-Congestion-Control/blob/9f4be2a9ead8a90e8bf732c66bd758c00e58e5be/traffic_gen/traffic_gen.py)：Python 2 风格、Poisson 到达、仿真输出格式。
- [custom_rand.py](https://github.com/alibaba-edu/High-Precision-Congestion-Control/blob/9f4be2a9ead8a90e8bf732c66bd758c00e58e5be/traffic_gen/custom_rand.py)：CDF 检查、线性插值和均值。
- [manifest.json](manifest.json)：固定 commit、原始 URL、校验和和统计。

本目录只记录来源，不自行替上游添加许可证声明；作者根目录及 traffic_gen 目录在该提交中未见独立 LICENSE，`simulation/LICENSE` 不能据此推定为整个仓库全部资料的授权。公开分发这些外部文件时应核对适用许可与课程引用要求。
