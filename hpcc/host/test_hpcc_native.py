#!/usr/bin/env python3
"""Portable native regression tests; no hardware or privileges required."""
import os,pathlib,subprocess,time,csv,tempfile,sys
source=pathlib.Path(__file__).with_name('hpcc_native.cpp')
with tempfile.TemporaryDirectory(prefix='hpcc-native-test-') as tmp:
 root=pathlib.Path(tmp);binary=root/'hpcc_native'
 subprocess.run(['g++','-O3','-std=c++17','-Wall','-Wextra',str(source),'-o',str(binary)],check=True)
 for label,dropdata,dropack in [('clean',0,0),('loss',23,19)]:
  d=root/label;d.mkdir();plan=d/'plan.tsv';plan.write_text(''.join(f'{i+1} 1 3 {5003 if i<19 else 1048576} {i*.0005}\n' for i in range(20)))
  epoch=time.time()+1;procs=[]
  for h in (1,3):
   log=(d/f'h{h}.log').open('w');procs.append(subprocess.Popen([str(binary),str(h),str(plan),str(epoch),str(d/f'h{h}'),'30',str(dropdata if h==3 else 0),str(dropack if h==3 else 0)],stdout=log,stderr=log,env={**os.environ,'HPCC_LOOPBACK':'1'}))
  rc=[p.wait(timeout=35) for p in procs];rows=list(csv.DictReader((d/'h1-flows.csv').open()))
  assert rc==[0,0],(label,rc,[p.read_text() for p in d.glob('*.log')])
  assert len(rows)==20 and all(r['status']=='ok' for r in rows)
  print(label,'flows',len(rows),'retransmissions',sum(int(r['retransmissions']) for r in rows),flush=True)
