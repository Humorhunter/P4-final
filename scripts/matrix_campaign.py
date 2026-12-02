#!/usr/bin/env python3
"""三个 Host 按同一清单执行；run 超时或输出失败立即中止该 Host 后续轮次。"""
import argparse,json,subprocess,sys,time,signal
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('mode',choices=['serve','run']);p.add_argument('--host',required=True,choices=['h1','h2','h3']);p.add_argument('--profile',choices=['symmetric-2g','asymmetric']);p.add_argument('--start',type=float);a=p.parse_args()
ip={'h1':'192.168.1.2','h2':'192.168.2.2','h3':'192.168.3.2'}[a.host]
if a.mode=='serve':
 children=[]
 try:
  for alg,port in [('cubic',5500),('dctcp',5501)]:
   log=open(alg+'-server.log','x');c=subprocess.Popen([sys.executable,'matrix_tcp.py','serve','--algorithm',alg,'--ip',ip,'--port',str(port),'--out',alg+'-receiver'],stdout=log,stderr=subprocess.STDOUT);children.append(c)
  Path('server-pids.json').write_text(json.dumps([c.pid for c in children]))
  def stop(*_):raise KeyboardInterrupt
  signal.signal(signal.SIGTERM,stop)
  print('RECEIVERS_STARTED',flush=True)
  while True:
   time.sleep(1)
   if any(c.poll() is not None for c in children):raise RuntimeError('receiver exited')
 except KeyboardInterrupt:pass
 finally:
  for c in children:
   if c.poll() is None:c.terminate()
  for c in children:c.wait(timeout=45)
else:
 runs=[r for r in json.loads(Path('plans/schedule.json').read_text()) if r['profile']==a.profile]
 assert a.start>time.time()+3
 Path('start-'+a.profile+'.json').write_text(json.dumps(vars(a)))
 for idx,r in enumerate(runs):
  start=a.start+idx*8
  if time.time()>start-1:raise RuntimeError('previous run overran next start; abort, no overlap')
  with open(r['name']+'-client.log','x') as log:
   c=subprocess.run([sys.executable,'matrix_tcp.py','run','--algorithm',r['algorithm'],'--ip',ip,'--host',a.host,'--port',str(5500 if r['algorithm']=='cubic' else 5501),'--run-id',str(r['index']+1),'--plan','plans/'+r['plan'],'--start',str(start),'--out',r['name']+'-sender'],stdout=log,stderr=subprocess.STDOUT)
  print(json.dumps({'run':r['name'],'index':r['index'],'exit':c.returncode,'finished':time.time()}),flush=True)
  if c.returncode:raise SystemExit(c.returncode)
 print('BLOCK_COMPLETED',a.profile,flush=True)
