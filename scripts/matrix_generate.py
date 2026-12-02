#!/usr/bin/env python3
"""四份公开 CDF × 五个场景 × 五个种子；两算法逐流共用计划。"""
import json,random,hashlib,argparse
from pathlib import Path
CDF={'WebSearch':'WebSearch_distribution.txt','FbHdp':'FbHdp_distribution.txt','AliStorage2019':'AliStorage2019.txt','GoogleRPC2008':'GoogleRPC2008.txt'}
HOSTS=['h1','h2','h3'];PAIRS=[(s,d) for s in HOSTS for d in HOSTS if s!=d]
def generate(root,out):
 out.mkdir(parents=True,exist_ok=False);runs=[]
 for scenario in ['fanin','alltoall','hotspot','burst','asymmetric']:
  for dataset,fn in CDF.items():
   raw=(root/fn).read_bytes(); pts=[tuple(map(float,l.split())) for l in raw.decode().splitlines() if l.strip()]
   assert pts[0]==(0,0) and pts[-1][1]==100
   assert all(b[0]>=a[0] and b[1]>a[1] for a,b in zip(pts,pts[1:]))
   mean=sum((x+y)/2*(b-a)/100 for (x,a),(y,b) in zip(pts,pts[1:]))
   for rep,seed in enumerate([11,22,33,44,55]):
    rng=random.Random(seed); sizes=[]
    for _ in range(300):
     u=rng.random()*100
     for (x,a),(y,b) in zip(pts,pts[1:]):
      if u<=b:sizes.append(max(1,int(x+(y-x)*(u-a)/(b-a))));break
    rng=random.Random(seed+1000);rows=[];offset=0
    offered=1500 if scenario in ['fanin','hotspot'] else 4500
    rate=min(offered*1e6/(8*mean),2000 if scenario in ['fanin','hotspot'] else 6000)
    for i,size in enumerate(sizes):
     offset+=rng.expovariate(rate)
     if scenario=='fanin':src=rng.choice(['h1','h2']);dst='h3';phase=0
     elif scenario=='hotspot':
      phase=i//100
      if i%100==0:offset=rng.expovariate(rate)
      dst=['h3','h2','h1'][phase] if rng.random()<.8 else rng.choice(HOSTS)
      src=rng.choice([h for h in HOSTS if h!=dst])
     else:src,dst=PAIRS[i%6];phase=0
     start=phase*2+offset
     tag='background'
     if scenario=='burst' and i%5==0:src=['h1','h2'][(i//5)%2];dst='h3';start=.4;tag='burst'
     rows.append({'id':i,'src':src,'dst':dst,'bytes':size,'offset':start,'phase':phase,'kind':tag})
    name=f'{scenario}-{dataset}-{seed}'
    plan={'name':name,'scenario':scenario,'dataset':dataset,'seed':seed,'cdf_sha256':hashlib.sha256(raw).hexdigest(),'mean_bytes':mean,'nominal_payload_mbps':offered,'flow_rate_cap':2000 if scenario in ['fanin','hotspot'] else 6000,'actual_poisson_rate':rate,'flows':rows}
    assert max(f['offset'] for f in rows)<5.8
    (out/(name+'.json')).write_text(json.dumps(plan,separators=(',',':')))
    for alg in (['cubic','dctcp'] if rep%2==0 else ['dctcp','cubic']):
     runs.append({'name':name+'-'+alg,'plan':name+'.json','algorithm':alg,'scenario':scenario,'dataset':dataset,'seed':seed,'index':len(runs),'offset':len(runs)*8,'profile':'asymmetric' if scenario=='asymmetric' else 'symmetric-2g'})
 (out/'schedule.json').write_text(json.dumps(runs,indent=2));print('plans',len(runs)//2,'runs',len(runs),'seconds',len(runs)*8)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--cdf',required=True);p.add_argument('--out',required=True);a=p.parse_args();generate(Path(a.cdf),Path(a.out))
