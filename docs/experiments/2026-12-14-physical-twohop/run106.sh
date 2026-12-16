#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
base=$PWD
export SDE=/flash/sde-9.4.0 SDE_INSTALL="$base/runtime"
vendor=/elite/fabric_switch/install
export LD_LIBRARY_PATH="$vendor/lib:/usr/lib"
pci=/sys/bus/pci/devices/0000:08:00.0
test "$(hostname)" = 48X8CZ-SBF-W1-1
test "$(cat /etc/onl/platform)" = x86-64-accton-as7716-32x-r0
test "$(cat "$pci/vendor")" = 0x1d1c
test "$(cat "$pci/device")" = 0x0010
conf=runtime/share/p4/targets/tofino/second106.conf
prog=runtime/share/tofinopd/second106
case "${1:-check}" in
  build)
    test "$(id -u)" != 0
    make -f "$SDE/sde94.mk" P4SRC=second106.p4 CTRL_SRCS=link106.c CTRL_BIN=link106 \
        CFLAGS='-std=gnu99 -Wall -Wextra -O2' SDE94_INSTALL="$SDE_INSTALL" \
        PCIE="$(readlink -f "$pci")" install ctrl
    for i in bin lib share/{VERSION,bf_rt_shared,bf_switchd,bfsys,cli,microp_fw,tofino_pd_api,tofino_sds_fw}; do
        if [ ! -e "runtime/$i" ]; then ln -s "$vendor/$i" "runtime/$i"; fi
    done
    ldd -r ./link106 > link-check.log 2>&1
    if grep -E 'undefined symbol|not found' link-check.log; then exit 1; fi
    sha256sum link106.c second106.p4 link106 "$conf" "$prog/bf-rt.json" "$prog/pipe/"{context.json,tofino.bin} > build.sha256
    ;;
  check|plan|cold) ;;
  *) echo "usage: bash run106.sh build|check|plan|cold [upstream-dev peer-mac-hex dst-mac-hex]" >&2; exit 2 ;;
esac
sha256sum -c build.sha256
grep -qF "$(readlink -f "$pci")" "$conf"
for table in pipe.Ig.links pipe.Eg.capacities pipe.Eg.bytes; do
    grep -qF "$table" "$prog/bf-rt.json"
done
if [ "${1:-check}" != cold ] && [ "${1:-check}" != plan ]; then exit 0; fi
test "$#" = 4
./link106 --plan "$2" "$3" "$4"
if [ "$1" = plan ]; then exit 0; fi

# Only the two verified cables, and only after confirming the far end independently.
test "$(id -u)" = 0
test -c /dev/bf0
test "$(readlink -f /sys/class/bf/bf0/device)" = "$(readlink -f "$pci")"
test "$(cat /proc/gpi/intf_0_abs/input)" = 0
test "$(cat /proc/gpi/intf_1_abs/input)" = 0
if pgrep -x 'contrl_test|hpcc_ctrl|bf_switchd|map106|switchd|contrl|test106|link106'; then
    echo 'Controller already present.' >&2
    exit 1
fi
if command -v fuser >/dev/null && fuser /dev/bf0; then exit 1; fi
dir=$(mktemp -d "$base/run.XXXXXXXX")
cd "$dir"
touch link.log
chgrp "$(id -gn cx-li23)" link.log .
chmod 640 link.log
chmod 750 .
echo "Log: $dir/link.log"
rc=0
timeout -k 10s 750s "$base/link106" --cold "$2" "$3" "$4" 2>&1 | tee link.log || rc=$?
printf 'EXIT %d\n' "$rc" >> link.log
exit "$rc"
