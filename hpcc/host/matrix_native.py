#!/usr/bin/env python3
"""Run identical published-CDF manifests on three HPCC endpoints; fail closed."""
import argparse,csv,json,pathlib,subprocess,time,urllib.request,hashlib,os
p=argparse.ArgumentParser();p.add_argument('host',type=int);p.add_argument('mode',choices=['worker','campaign']);p.add_argument('--group',default='pilot');a=p.parse_args()
ROOT=pathlib.Path(__file__).resolve().parent; os.chdir(ROOT); (ROOT/'runs').mkdir(exist_ok=True)
def write(name,obj):
 q=ROOT/(name+'.tmp');q.write_text(json.dumps(obj));q.replace(ROOT/name)
def get(host,name):
 with urllib.request.urlopen(f'http://192.168.{host}.2:18080/{name}',timeout=2) as r:return json.load(r)
def counters():
 lines=pathlib.Path('/proc/net/snmp').read_text().splitlines();result={}
 for i in range(0,len(lines)-1,2):
  if lines[i].startswith('Udp:'):result=dict(zip(lines[i].split()[1:],map(int,lines[i+1].split()[1:])))
 return result
def run(job):
 name=job['name'];d=ROOT/'runs'/name;d.mkdir(exist_ok=False);before=counters();t=time.time()
 write(f'status-h{a.host}.json',{'name':name,'status':'running','epoch':job['epoch']})
 with (d/f'h{a.host}.log').open('w') as log:
  rc=subprocess.call(['./hpcc_native',str(a.host),'plans/'+name+'.tsv',str(job['epoch']),str(d/f'h{a.host}'),str(job.get('timeout',60))],stdout=log,stderr=log)
 after=counters();meta={'name':name,'host':a.host,'status':'done','rc':rc,'start_call':t,'finished':time.time(),'epoch':job['epoch'],'udp_before':before,'udp_after':after,'udp_delta':{k:after[k]-before.get(k,0) for k in after},'binary_sha256':hashlib.sha256((ROOT/'hpcc_native').read_bytes()).hexdigest()}
 (d/f'h{a.host}-meta.json').write_text(json.dumps(meta,indent=2));write(f'status-h{a.host}.json',meta)
 print(json.dumps(meta),flush=True);return rc
if a.mode=='worker':
 write(f'status-h{a.host}.json',{'status':'ready'});last=None
 while True:
  try:job=get(1,'control.json')
  except Exception:time.sleep(.2);continue
  if job.get('stop'):break
  if job.get('name') and job['name']!=last:
   last=job['name'];run(job)
  time.sleep(.1)
else:
 index=json.loads((ROOT/'index.json').read_text());names=index[a.group]
 for name in names:
  if (ROOT/'runs'/name).exists():raise SystemExit('Refusing overwrite '+name)
  job={'name':name,'epoch':time.time()+2,'timeout':60};write('control.json',job);rc=run(job)
  deadline=time.monotonic()+70;statuses={1:get(1,'status-h1.json')}
  while len(statuses)<3 and time.monotonic()<deadline:
   for h in [2,3]:
    try:
     st=get(h,f'status-h{h}.json')
     if st.get('name')==name and st.get('status')=='done':statuses[h]=st
    except Exception:pass
   time.sleep(.1)
  (ROOT/'runs'/name/'all-status.json').write_text(json.dumps(statuses,indent=2))
  if len(statuses)!=3 or any(st['rc'] for st in statuses.values()):raise SystemExit('FAILED '+name)
  print('ROUND_OK '+name,flush=True)
 print('CAMPAIGN_DONE '+a.group,flush=True)
