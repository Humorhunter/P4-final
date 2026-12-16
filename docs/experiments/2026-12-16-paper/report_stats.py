"""Paired workload, steady-state, and two-bottleneck summaries from the same validated records."""
from collections import defaultdict
from pathlib import Path
import argparse
import csv
import gzip
import json
from statistics import median
import random
import math
import io

from audit import BASE, CC, check, quantile, packed, write_csv

SCENES=('fanin','burst','alltoall','hotspot','asymmetric')
WORK=('WebSearch','FbHdp','AliStorage2019','GoogleRPC2008')

def ratio_ci(groups,key,a,b):
    # Resample input seeds as blocks within each workload, retaining all hop/scenario observations.
    by=defaultdict(lambda:defaultdict(list))
    for r in groups:
        by[r['dataset']][r['seed_or_repeat']].append(float(r[a+'_'+key])/float(r[b+'_'+key]))
    rng=random.Random(7612)
    estimates=[]
    for _ in range(2000):
        draw=[]
        for seeds in by.values():
            obs=list(seeds.values())
            for sample in rng.choices(obs,k=len(obs)):
                draw.extend(sample)
        estimates.append(median(draw))
    return quantile(estimates,2.5),quantile(estimates,97.5)

def paired(src,matched,strict):
    pairs=[]
    for field in ('all',*SCENES,*WORK,'hop1','hop2','fairness','crossing'):
        subset=[r for r in matched if (field==r['scenario'] or (
            r['scenario'] in SCENES and field in ('all',r['dataset'],'hop'+r['bottleneck_hop'])))]
        if not subset:continue
        long=field in ('fairness','crossing')
        for key in (('common_gbps','jain') if long else
            ('fct_p50_ms','fct_p95_ms','fct_p99_ms','goodput_gbps','egress_gbps','data_p99_ms')):
            for a,b in [('hpcc','dctcp'),('hpcc','cubic'),('dctcp','cubic')]:
                rat=[float(r[a+'_'+key])/float(r[b+'_'+key]) for r in subset]
                lo,hi=ratio_ci(subset,key,a,b) if strict and field=='all' else ('','')
                pairs.append(dict(group=field,metric=key,numerator=a,denominator=b,
                    n=len(rat),ratio_median=median(rat),p25=quantile(rat,25),p75=quantile(rat,75),
                    wins=sum(v<1 if key.endswith('_ms') else v>1 for v in rat),
                    ties=sum(v==1 for v in rat),block_lo=lo,block_hi=hi))
    write_csv(src/'paired-summary.csv',pairs)

def bracket(points,col,t):
    for (x,a),(y,b) in zip(points,points[1:]):
        if x<=t<=y:
            return a[col]+(b[col]-a[col])*(t-x)/(y-x)
    raise ValueError(('sample boundary',t))

def steady(r,folder):
    raw=packed(folder/'meter.z')['points']
    epoch=float(r['epoch'])
    points=[]
    total={s:0 for s in ['196','134']}
    for a,b,table in raw:
        t=(a+b)*.5e-9-epoch
        if points:
            for idx in total:
                total[idx]+=(table[idx][3]-prev[idx][3])%2**32
        prev=table
        points.append((t,dict(total)))
    result={k:r[k] for k in ('order','scenario','seed_or_repeat','bottleneck_hop','algorithm',
        'common_gbps','jain','h1_gbps','h2_gbps','through_gbps','first_only_gbps','second_only_gbps',
        'udp_rcvbuf','retransmissions','retry_pct','boundary_gap_ms','cpu_s')}
    for k,idx in enumerate(['196','134'],1):
        g=(bracket(points,idx,5)-bracket(points,idx,1))*8/4e9
        result['hop%d_gbps'%k]=g
        result['hop%d_utilization'%k]=g/(float(r['h3_hop%d_kbps'%k])*1e-6)
        result['hop%d_peak_cells'%k]=max(d[idx][0] for a,b,d in raw if 1<(a+b)*.5e-9-epoch<5)
    if r['scenario']=='crossing':
        result['payload_first']=float(r['through_gbps'])+float(r['first_only_gbps'])
        result['payload_second']=float(r['through_gbps'])+float(r['second_only_gbps'])
    else:
        result['payload_first']=result['payload_second']=float(r['common_gbps'])
    return result

def controls(r,folder):
    by_flow={}
    ends=defaultdict(dict)
    for h in (1,2,3):
        f=packed(folder/('h%d.z'%h))['files']
        for t in csv.DictReader(io.StringIO(f['hp-control.csv'])):
            by_flow[int(t['id'])]=t
        for z in csv.DictReader(io.StringIO(f['hp-flows.csv'])):
            ends[int(z['id'])]['sender' if int(z['src'])==h else 'receiver']=z
    check(set(by_flow)==set(ends),'last sample IDs',folder)
    counts=defaultdict(int)
    for fid,last in by_flow.items():
        tx=ends[fid]['sender']
        rx=ends[fid]['receiver']
        check(int(last['acked'])==int(tx['bytes']),'final acknowledgment',folder,fid)
        count=int(tx['int_samples'])
        check(int(last['updates'])+int(last['resets'])+1<=count,'telemetry accounting')
        counts['flows']+=1
        counts['data_frames']+=int(tx['tx_packets'])
        counts['ack_frames']+=int(rx['rx_packets'])
        counts['samples']+=count
        counts['updates']+=int(last['updates'])
        counts['initial_only']+=int(int(last['updates'])==0)
        counts['resets']+=int(last['resets'])
    counts['int_data_bytes']=counts['data_frames']*18
    counts['int_ack_bytes']=counts['ack_frames']*18
    return dict(order=r['order'],scenario=r['scenario'],**counts)

def breakdown(rows,matched,src):
    groups={str(r[c+'_order']):(i,c) for i,r in enumerate(matched)
        if r['scenario'] in SCENES for c in CC}
    byid=defaultdict(dict)
    with gzip.open(src/'flows.csv.gz','rt') as source:
        for r in csv.DictReader(source):
            if r['order'] not in groups or r['kind']!='cdf':continue
            g,c=groups[r['order']]
            byid[g,int(r['id'])][c]=(int(r['bytes']),int(r['src']),int(r['dst']),
                float(r['offset_s']),float(r['fct_ms']),float(r['data_ms']))
    cuts=defaultdict(list)
    for triple in byid.values():
        check(len(triple)==3 and len({a[:4] for a in triple.values()})==1,'unpaired flow')
        n=triple['hpcc'][0]
        bucket='1_le_100KiB' if n<=102400 else ('2_mid' if n<2**20 else '3_ge_1MiB')
        cuts[bucket].append(triple)
        if n>=10*2**20:cuts['4_ge_10MiB'].append(triple)
        if n<=1200:cuts['0_one_data_segment'].append(triple)
    result=[]
    for group,lst in sorted(cuts.items()):
        for c in CC:
            result.append(dict(size=group,algorithm=c,count=len(lst),
                median_fct_ms=median(t[c][4] for t in lst),
                p99_fct_ms=quantile([t[c][4] for t in lst],99),
                median_ratio_to_dctcp=median(t[c][4]/t['dctcp'][4] for t in lst),
                median_data_ratio_to_dctcp=median(t[c][5]/t['dctcp'][5] for t in lst),
                faster_than_dctcp=sum(t[c][4]<t['dctcp'][4] for t in lst)))
    if result:write_csv(src/'size.csv',result)

def summarize(src,root,partial):
    rows=list(csv.DictReader((src/'rounds.csv').open()))
    groups=list(csv.DictReader((src/'matched.csv').open()))
    if not partial:
        check(len(rows)==645 and len(groups)==215,'complete data required')
    paired(src,groups,not partial)
    breakdown(rows,groups,src)
    ctl=[];long=[]
    for row in rows:
        folder=root/row['job']
        if row['scenario'] in ('fairness','crossing'):
            long.append(steady(row,folder))
        if row['algorithm']=='hpcc':
            ctl.append(controls(row,folder))
    if long:write_csv(src/'steady.csv',long)
    if ctl:write_csv(src/'feedback.csv',ctl)
    roll=[]
    for scene in ('mixed',*SCENES,*WORK,'fairness','crossing'):
        for c in CC:
            sel=[r for r in rows if r['algorithm']==c and
                (r['scenario']==scene or (r['scenario'] in SCENES and scene in ('mixed',r['dataset'])))]
            if not sel:continue
            res=dict(scene=scene,algorithm=c,n=len(sel))
            for key in ('fct_p50_ms','fct_p95_ms','fct_p99_ms','data_p99_ms','launch_p95_ms',
                        'goodput_gbps','egress_gbps','common_gbps','jain','q1_max_cells',
                        'q2_max_cells','through_gbps','first_only_gbps','second_only_gbps'):
                v=[float(r[key]) for r in sel if r[key]!='']
                res[key]=median(v) if v else ''
            for key in ('flows','bytes','affected','retry_bytes','retransmissions','udp_rcvbuf'):
                res[key]=sum(int(r[key]) for r in sel)
            res['affected_pct']=100*res['affected']/res['flows']
            res['retry_pct']=100*res['retry_bytes']/res['bytes']
            res['cpu_s_per_GiB']=sum(float(r['cpu_s']) for r in sel)*2**30/res['bytes']
            res['host_drop_rounds']=sum(int(r['udp_rcvbuf'])>0 for r in sel)
            res['median_peak_cells']=median(max(int(r[k]) for k in ('q1_max_cells','q2_max_cells'))
                for r in sel if r['q1_max_cells'] and r['q2_max_cells'])
            roll.append(res)
    write_csv(src/'rollup.csv',roll)
    print('rows',len(rows),'matched',len(groups),'steady',len(long),'feedback',len(ctl))

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--src',type=Path,default=BASE/'analysis')
    p.add_argument('--root',type=Path,default=BASE/'runs/session1/records')
    p.add_argument('--partial',action='store_true')
    a=p.parse_args()
    summarize(a.src,a.root,a.partial)
