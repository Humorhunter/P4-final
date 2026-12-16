#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
test "$SDE_INSTALL" = /root/bf-sde-9.13.0/install
mkdir -p .build runs
if [ "${1:-}" != --controller-only ]; then
    "$SDE_INSTALL"/bin/bf-p4c --target tofino --arch tna --std p4-16 \
        --bf-rt-schema .build/bf-rt.json -o .build perf630.p4 2>&1 | tee runs/compile.txt
fi
test -s .build/pipe/tofino.bin
gcc -I"$SDE_INSTALL/include" -std=gnu11 -O2 -Wall -Wextra -L/usr/local/lib \
    -L"$SDE_INSTALL/lib" switch.c "$SDE_INSTALL/lib/libboost_system.so.1.67.0" \
    -o .build/perf_switch -ldriver -lbfutils -lm -lpthread -lboost_system -Wl,-rpath="$SDE_INSTALL/lib"
ldd -r .build/perf_switch >runs/link.txt 2>&1
if grep -E 'undefined symbol|not found' runs/link.txt; then exit 2; fi
python3 - <<'PY'
from pathlib import Path
import json,os
base=Path('.build').resolve()
old=Path(os.environ['SDE_INSTALL'])/'share/p4/targets/tofino/hpcc_int.conf'
c=json.loads(old.read_text())
prog,=c['p4_devices'][0]['p4_programs']
assert prog['program-name']=='hpcc_int'
pipe,=prog['p4_pipelines']
assert pipe['p4_pipeline_name']=='pipe'
prog['program-name']='perf630'
prog['bfrt-config']=str(base/'bf-rt.json')
pipe.update(path=str(base),context=str(base/'pipe/context.json'),config=str(base/'pipe/tofino.bin'))
(base/'perf630.conf').write_text(json.dumps(c,indent=2)+'\n')
tables={t['name'] for t in json.loads((base/'bf-rt.json').read_text())['tables']}
assert {'pipe.Ig.paths','pipe.Ig.crossing','pipe.Ig.local_arp','pipe.Eg.capacities','pipe.Eg.bytes','pipe.Eg.ticks'} <= tables,tables
PY
sha256sum perf630.p4 switch.c .build/{perf_switch,perf630.conf,bf-rt.json,pipe/context.json,pipe/tofino.bin} > .build/hashes
sha256sum -c .build/hashes
