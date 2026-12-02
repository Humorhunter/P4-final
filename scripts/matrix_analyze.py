#!/usr/bin/env python3
"""离线合并三个 Host，逐 ID 对比清单、接收记录与配对运行，输出精确分位数。"""
import json,gzip,csv,statistics,math,argparse,bisect,hashlib
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('root');a=p.parse_args();root=Path(a.root)
runs=json.loads((root/'matrix-plans/schedule.json').read_text());hosts={h:json.loads(gzip.decompress((root/(h+'-verified-results.json.gz')).read_bytes())) for h in ['h1','h2','h3']}
for h,x in hosts.items():assert x['host']==h and not x['errors'],(h,x['errors'][:3]);assert len(x['runs'])==200
lookup={h:{r['name']:r for r in x['runs']} for h,x in hosts.items()};allrows=[];perrun=[]
def quantile(v,q):
 v=sorted(v)
 if not v:return None
 pos=(len(v)-1)*q;lo=int(pos);hi=min(lo+1,len(v)-1);return v[lo]*(hi-pos)+v[hi]*(pos-lo) if hi!=lo else v[lo]
for run in runs:
 planpath=root/'matrix-plans'/run['plan'];plan=json.loads(planpath.read_text());expected={f['id']+1000000*(run['index']+1):f for f in plan['flows']};seen={};recv=0
 for h in hosts:
  rr=lookup[h][run['name']];recv+=rr['received'];assert rr['received']==rr['expected_received']
  assert hosts[h]['hashes']['plans/'+run['plan']]==hashlib.sha256(planpath.read_bytes()).hexdigest()
  for v in rr['metrics']:
   fid,fct,late,launch,retrans,ecn,enabled,ce,alpha=v;assert fid not in seen and fid in expected
   f=expected[fid];assert f['src']==h;seen[fid]=v
   row=dict(run=run['name'],scenario=run['scenario'],dataset=run['dataset'],seed=run['seed'],algorithm=run['algorithm'],**f);row.update(fct_ms=fct,lateness_ms=late,launch_epoch=launch,retrans=retrans,ecn=ecn,dctcp_enabled=enabled,delivered_ce=ce,alpha=alpha);allrows.append(row)
 assert set(seen)==set(expected) and recv==len(expected)
 selected=[seen[fid] for fid,f in expected.items() if f['kind']!='long-background'];fcts=[v[1] for v in selected]
 start=min(v[3] for v in seen.values());end=max(v[3]+v[1]/1000 for v in seen.values());sent_bytes=sum(f['bytes'] for f in expected.values())
 perrun.append(dict(run=run['name'],scenario=run['scenario'],dataset=run['dataset'],seed=run['seed'],algorithm=run['algorithm'],flows=len(selected),all_flows=len(seen),bytes=sent_bytes,span_seconds=end-start,goodput_mbps=sent_bytes*8/(end-start)/1e6,fct_p50_ms=quantile(fcts,.5),fct_p95_ms=quantile(fcts,.95),fct_p99_ms=quantile(fcts,.99),late_p99_ms=quantile([v[2] for v in selected],.99),retrans=sum(v[4] for v in seen.values()),delivered_ce=sum(v[7] for v in seen.values()),start_epoch=start,end_epoch=end))
# 固定背景流从 CDF 各分位数排除，单独保留原始行。
summary=[]
for scenario in ['fanin','alltoall','hotspot','burst','asymmetric']:
 for dataset in ['WebSearch','FbHdp','AliStorage2019','GoogleRPC2008']:
  for alg in ['cubic','dctcp']:
   rs=[r for r in allrows if r['scenario']==scenario and r['dataset']==dataset and r['algorithm']==alg and r['kind']!='long-background'];pr=[r for r in perrun if r['scenario']==scenario and r['dataset']==dataset and r['algorithm']==alg];assert len(rs)==1500 and len(pr)==5
   f=[r['fct_ms'] for r in rs];s=[r['fct_ms'] for r in rs if r['bytes']<=65536];b=[r['fct_ms'] for r in rs if r['kind']=='burst']
   summary.append(dict(scenario=scenario,dataset=dataset,algorithm=alg,n=len(rs),fct_p50_ms=quantile(f,.5),fct_p95_ms=quantile(f,.95),fct_p99_ms=quantile(f,.99),short_n=len(s),short_p99_ms=quantile(s,.99),burst_n=len(b),burst_p99_ms=quantile(b,.99),mean_run_p99_ms=statistics.mean(r['fct_p99_ms'] for r in pr),run_p99_min_ms=min(r['fct_p99_ms'] for r in pr),run_p99_max_ms=max(r['fct_p99_ms'] for r in pr),late_p99_ms=quantile([r['lateness_ms'] for r in rs],.99),late_max_ms=max(r['lateness_ms'] for r in rs),retrans=sum(r['retrans'] for r in pr),delivered_ce=sum(r['delivered_ce'] for r in pr),mean_goodput_mbps=statistics.mean(r['goodput_mbps'] for r in pr)))
for name,rs in [('flows.csv',allrows),('runs.csv',perrun),('summary.csv',summary)]:
 with (root/name).open('w') as f:w=csv.DictWriter(f,fieldnames=list(rs[0]));w.writeheader();w.writerows(rs)
overlap=[]
for run in runs:
 if run['scenario']!='burst':continue
 rr=[r for r in allrows if r['run']==run['name']];bg=[r for r in rr if r['kind']=='long-background'];burst=[r for r in rr if r['kind']=='burst']
 overlap.append({'run':run['name'],'burst_count':len(burst),'overlap_count':sum(any(b['launch_epoch']<=r['launch_epoch']<=b['launch_epoch']+b['fct_ms']/1000 for b in bg) for r in burst),'burst_launch_spread_ms':(max(r['launch_epoch'] for r in burst)-min(r['launch_epoch'] for r in burst))*1000})
(root/'burst-overlap.json').write_text(json.dumps(overlap,indent=2))
(root/'summary.json').write_text(json.dumps(summary,indent=2));(root/'audit.json').write_text(json.dumps({'hosts':3,'runs':len(perrun),'cdf_flows':60000,'all_flows':len(allrows),'received_match':True,'plan_hashes_match':True,'unique_ids':True,'dctcp_enabled_all':all(r['dctcp_enabled'] and r['ecn'] for r in allrows if r['algorithm']=='dctcp'),'cubic_ecn_count':sum(r['ecn'] for r in allrows if r['algorithm']=='cubic')},indent=2))
for r in summary:print(r['scenario'],r['dataset'],r['algorithm'],'p99',round(r['fct_p99_ms'],3),'retrans',r['retrans'],'late99',round(r['late_p99_ms'],3))
