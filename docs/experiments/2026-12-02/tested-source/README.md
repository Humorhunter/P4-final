# 被测源码快照

`cubic/switch/`、`cubic/ctrl/`、`cubic/Makefile` 及两个旧主机辅助脚本来自本轮编译前的 `source-before.tgz`，已排除 macOS 元数据。`cubic/config.h` 是同步时从活动目录补齐的编译依赖，未声称它有编译前归档。

本轮流量实际使用上一级 `source/matrix_*.py`。编译记录见上一级 `build.log`、`build.exit`。快照用于核对运行实现，不代表仓库顶层 `cubic/` 已合并这些修改；顶层 `hpcc/` 同样未改动。

在已配置 SDE 的交换机 root shell，可在此 `cubic/` 下运行 `make switch-p4 ctrl-test` 构建。构建不代表加载；重新加载需协调停机和恢复，不能并行启动第二个实例。本次同步未构建或加载。

同步时对比 Git 顶层发现差异的文件为 `switch/header.p4`、`switch/parser.p4`、`switch/simple_forward.p4`、`ctrl/switch_config.h`。复现本轮应核对本快照，不能假设顶层当前代码与本轮被测实现相同。
