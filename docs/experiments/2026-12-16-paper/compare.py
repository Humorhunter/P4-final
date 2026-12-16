"""Paired comparisons from audit.py. Only complete triples enter the analysis."""
import argparse
from collections import defaultdict
import csv
from pathlib import Path
from statistics import median

from audit import BASE,CC,group,write_csv,check


def compare(src):
    groups=defaultdict(dict)
    ports=[]
    sparse=[]
    pressure=[]
    detail=['order','scenario','dataset','seed_or_repeat','bottleneck_hop','algorithm',
            'h1_rcvbuf','h2_rcvbuf','h3_rcvbuf','udp_rcvbuf','retransmissions','affected',
            'fct_p99_ms','goodput_gbps']
    for r in csv.DictReader((src/'rounds.csv').open()):
        if int(r['udp_rcvbuf']):
            pressure.append({k:r[k] for k in detail})
        if int(r['peak_observations'])<10:
            sparse.append({k:r[k] for k in ('order','scenario','dataset','seed_or_repeat',
                          'bottleneck_hop','algorithm','batch_s','peak_observations','max_gap_ms')})
        for d in (() if r['scenario']=='crossing' else (1,2,3)):
            columns=['h%d_hop%d_'%(d,hop) for hop in (1,2)]
            a,b=[int(r[key+'bytes']) for key in columns]
            check(a>0 and b>0,'missing active port',r['order'],d)
            ports.append(dict(order=r['order'],scenario=r['scenario'],dataset=r['dataset'],
                              seed=r['seed_or_repeat'],slow=r['bottleneck_hop'],algorithm=r['algorithm'],
                              dst=d,hop1_bytes=a,hop2_bytes=b,delta_bytes=a-b,
                              hop1_kbps=r[columns[0]+'kbps'],hop2_kbps=r[columns[1]+'kbps'],
                              hop1_gbps=r[columns[0]+'gbps'],hop2_gbps=r[columns[1]+'gbps']))
        if r['scenario'] not in ('fairness','crossing'):
            groups[group(r)][r['algorithm']]=r
    write_csv(src/'ports.csv',ports)
    write_csv(src/'host_pressure.csv',pressure,detail)
    write_csv(src/'sparse_queue_samples.csv',sparse,['order','scenario','dataset','seed_or_repeat',
              'bottleneck_hop','algorithm','batch_s','peak_observations','max_gap_ms'])
    complete=[g for g in groups.values() if set(g)==set(CC)]
    results=[]
    for scene in ('all','fanin','burst','alltoall','hotspot','asymmetric'):
        for hop in ('both','1','2'):
            chosen=[g for g in complete if (scene=='all' or g['hpcc']['scenario']==scene)
                    and (hop=='both' or g['hpcc']['bottleneck_hop']==hop)]
            for subset in ['all','no_hpcc_rcvbuf_errors']:
                valid=[g for g in chosen if subset=='all' or int(g['hpcc']['udp_rcvbuf'])==0]
                if not valid:
                    continue
                for cc in CC:
                    runs=[g[cc] for g in valid]
                    def total(key):
                        return sum(int(r[key]) for r in runs)
                    def med(key):
                        return median(float(r[key]) for r in runs)
                    row=dict(scenario=scene,hop=hop,subset=subset,algorithm=cc,
                             groups=len(valid),excluded=len(chosen)-len(valid),
                             flows=total('flows'),cdf=total('cdf'),all_bytes=total('bytes'),
                             affected=total('affected'),affected_pct=total('affected')/total('flows')*100,
                             cdf_affected_pct=total('cdf_affected')/total('cdf')*100,
                             retry_bytes=total('retry_bytes'),retry_pct=total('retry_bytes')/total('bytes')*100,
                             events=total('retransmissions'),events_per_gib=total('retransmissions')*2**30/total('bytes'),
                             host_loss_rounds=sum(int(r['udp_rcvbuf'])>0 for r in runs),
                             host_rcvbuf=total('udp_rcvbuf'),nonzero_rounds=sum(int(r['affected'])>0 for r in runs))
                    for key in ('fct_p50_ms','fct_p95_ms','fct_p99_ms','data_p99_ms','goodput_gbps',
                                'egress_gbps','launch_p95_ms'):
                        row[key]=med(key)
                    for key in ('fct_p99_ms','data_p99_ms','goodput_gbps'):
                        ratios=[float(g[cc][key])/float(g['dctcp'][key]) for g in valid]
                        row[key+'_ratio_to_dctcp']=median(ratios)
                        row[key+'_lower_than_dctcp']=sum(v<1 for v in ratios)
                    results.append(row)
    write_csv(src/'sensitivity.csv',results)
    switches=[]
    by_id=defaultdict(dict)
    for g in complete:
        for cc,r in g.items():
            by_id[(r['scenario'],r['dataset'],r['seed_or_repeat'],cc)][r['bottleneck_hop']]=r
    for key,both in sorted(by_id.items()):
        if len(both)!=2:
            continue
        a,b=both['1'],both['2']
        check(a['sha256']==b['sha256'],'hop pairing')
        row=dict(zip(('scenario','dataset','seed_or_repeat','algorithm'),key))
        row.update(first_order=a['order'],second_order=b['order'],sha256=a['sha256'],
                   p99_second_over_first=float(b['fct_p99_ms'])/float(a['fct_p99_ms']),
                   goodput_second_over_first=float(b['goodput_gbps'])/float(a['goodput_gbps']))
        for i,r in enumerate([a,b],1):
            q=[int(r['q%d_max_cells'%j]) if r['q%d_max_cells'%j] else None for j in [1,2]]
            bucket='missing'
            if None not in q:
                if max(q)<820:
                    bucket='below_820'
                elif q[0]==q[1]:
                    bucket='tie'
                elif q[i-1]>q[2-i]:
                    bucket='configured'
                else:
                    bucket='other'
            row['peak_when_slow%d'%i]=bucket
            row['q1_slow%d'%i],row['q2_slow%d'%i]=q
            if key[3]=='hpcc':
                v=[int(r['u1_larger']),int(r['u2_larger'])]
                row['int_slow%d_fraction'%i]=v[i-1]/sum(v) if sum(v) else ''
            else:
                row['int_slow%d_fraction'%i]=''
        switches.append(row)
    if switches:
        write_csv(src/'swap.csv',switches)
    print('triples',len(complete),'matched swaps',len(switches))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--src',type=Path,default=BASE/'analysis')
    compare(parser.parse_args().src)
