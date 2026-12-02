#!/usr/bin/env python3
"""固定配对的初测；各轮预留 15 秒，不允许超时轮继续污染下一轮。"""
import argparse,json,subprocess,sys,time,os,signal
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('mode',choices=['serve','run']);p.add_argument('--host');p.add_argument('--start',type=float);a=p.parse_args()
runs=[]
for j,seed in enumerate([11,22,33]):
 for k,cdf in enumerate(['WebSearch','FbHdp']):
  algs=['cubic','dctcp'] if (j+k)%2==0 else ['dctcp','cubic']
  for alg in algs:runs.append({'name':f'{cdf}-{seed}-{alg}','algorithm':alg,'plan':f'plans/{cdf}-{seed}.json','port':5410+len(runs),'offset':15*len(runs)})
Path('runs.json').write_text(json.dumps(runs,indent=2))
if a.mode=='serve':
 children=[]
 try:
  for r in runs:
   log=open(r['name']+'-server.log','x')
   c=subprocess.Popen([sys.executable,'cdf_tcp.py','serve','--algorithm',r['algorithm'],'--ip','192.168.3.2','--port',str(r['port']),'--out',r['name']+'-receiver'],stdout=log,stderr=subprocess.STDOUT);children.append(c)
  Path('campaign-servers.json').write_text(json.dumps([c.pid for c in children]))
  def stop(*_):raise KeyboardInterrupt
  signal.signal(signal.SIGTERM,stop)
  print('12 receiver listeners started',flush=True)
  while True:
   time.sleep(1)
   if any(c.poll() is not None for c in children):raise RuntimeError('receiver failed')
 except KeyboardInterrupt:pass
 finally:
  for c in children:
   if c.poll() is None:c.terminate()
  for c in children:c.wait(timeout=45)
else:
 assert a.host in ['h1','h2'] and a.start>time.time()+3
 Path('campaign-start.json').write_text(json.dumps({'host':a.host,'start':a.start}))
 for r in runs:
  start=a.start+r['offset']
  with open(r['name']+'-client.log','x') as log:
   c=subprocess.run([sys.executable,'cdf_tcp.py','run','--algorithm',r['algorithm'],'--ip','192.168.1.2' if a.host=='h1' else '192.168.2.2','--host',a.host,'--port',str(r['port']),'--plan',r['plan'],'--start',str(start),'--out',r['name']+'-sender'],stdout=log,stderr=subprocess.STDOUT)
  print(r['name'],'exit',c.returncode,'finished',time.time(),flush=True)
  if c.returncode:raise SystemExit(c.returncode)
 print('ALL_12_RUNS_DONE',flush=True)
