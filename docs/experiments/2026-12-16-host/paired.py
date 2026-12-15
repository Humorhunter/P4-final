"""Generate paired, descriptive comparisons. No cross-batch pooling."""
import argparse
from collections import defaultdict
import csv
from pathlib import Path
import random
from statistics import median
from analyze import HERE, RX, VALIDATION, VARIANTS, GROUP, add_stage_options, suffix
from audit import check, quantile, write_csv

COMMON=('cpu_s','user','system','goodput_gbps','egress_gbps','affected_pct','retry_pct',
        'udp_rcvbuf','udp_sndbuf','int_samples','q1_p95_cells','q2_p95_cells')
CDF=('fct_p50_ms','fct_p95_ms','fct_p99_ms','data_p99_ms','launch_p95_ms','scheduled_p99_ms',
     'large_p50_ms','elephant_p50_ms')
LONG=('common_gbps','common_egress_gbps','payload_share','jain','common_cpu_s',
      'common_cpu_s_per_gib','sender_cpu_s','rx_cpu_s')
HIGHER={'goodput_gbps','egress_gbps','common_gbps','common_egress_gbps','jain','payload_share'}


def scopes(row):
    if row['scenario']=='fairness':
        yield 'long'
        yield 'long:hop'+row['bottleneck_hop']
    else:
        yield 'workload'
        yield 'scenario:'+row['scenario']
        yield 'dataset:'+row['dataset']
        yield 'mix:'+row['scenario']+'-'+row['dataset']
        yield 'hop:'+row['bottleneck_hop']


def summarize(rows,stage):
    out=[]
    by_scope=defaultdict(lambda:defaultdict(dict))
    for row in rows:
        for group in scopes(row):
            by_scope[group][tuple(row[k] for k in GROUP)][row['variant']]=row
    variants=VALIDATION if stage=='-validation' else RX if stage=='-rx' else VARIANTS
    rollup=[]
    for scope,group in sorted(by_scope.items()):
        valid={k:g for k,g in group.items() if set(g)==set(variants)}
        if not valid:
            continue
        fields=COMMON+(LONG if scope.startswith('long') else CDF)
        for v in variants:
            d=[g[v] for g in valid.values()]
            total=lambda k:sum(float(row[k] or 0) for row in d)
            record=dict(scope=scope,variant=v,n=len(d),bytes=int(total('bytes')),flows=int(total('flows')),
                        count_rx_loss=sum(float(r['udp_rcvbuf'])>0 for r in d),
                        udp_rcvbuf=int(total('udp_rcvbuf')),udp_sndbuf=int(total('udp_sndbuf')),
                        udp_checksum=int(total('udp_checksum')),udp_noports=int(total('udp_noports')),
                        retry_bytes=int(total('retry_bytes')),retransmissions=int(total('retransmissions')),
                        affected=int(total('affected')),affected_pct=100*total('affected')/total('flows'),
                        retry_pct=100*total('retry_bytes')/total('bytes'),
                        cpu_total_s=total('cpu_s'),cpu_per_gib=total('cpu_s')*2**30/total('bytes'),
                        ack_calls=int(total('ack_calls')),ack_sent=int(total('ack_sent')),
                        int_samples=int(total('int_samples')),blocked=int(total('blocked')))
            for metric in COMMON+CDF+LONG:
                x=[float(r[metric]) for r in d if r[metric]!='']
                record[metric+'_median']=median(x) if x else ''
            rollup.append(record)
        comparisons=[(variants[0],'legacy'),(variants[0],'dctcp')] if stage!='-rx' else [
            ('queue','fast'),('spin','fast'),('queue','spin')]
        for a,b in comparisons:
            for metric in fields:
                cells=[(k,float(g[a][metric]),float(g[b][metric])) for k,g in valid.items()
                       if g[a][metric]!='' and g[b][metric]!='']
                if not cells:
                    continue
                deltas=[x-y for _,x,y in cells]
                ratios=[x/y for _,x,y in cells if y>0]
                rec=dict(scope=scope,a=a,b=b,metric=metric,n=len(cells),median_a=median(x for _,x,y in cells),
                         median_b=median(y for _,x,y in cells),difference=median(deltas),
                         lower=sum(t<0 for t in deltas),equal=sum(t==0 for t in deltas),
                         higher=sum(t>0 for t in deltas),ratio_n=len(ratios),ratio_median='',q25='',q75='',
                         ci_lo='',ci_hi='')
                if ratios:
                    rec.update(ratio_median=median(ratios),q25=quantile(ratios,25),q75=quantile(ratios,75))
                # 一份清单的两种瓶颈共享流量，alltoall 与 asymmetric 也可能共用输入。
                # 分布内重抽整组 seed，同时保留所有场景和瓶颈位置。
                if scope in ('workload','long') and len(ratios)==len(valid) and metric in (
                        'goodput_gbps','cpu_s','common_gbps','common_cpu_s_per_gib','fct_p99_ms',
                        'scheduled_p99_ms','data_p99_ms','jain'):
                    blocks=defaultdict(lambda:defaultdict(list))
                    for k,x,y in cells:
                        blocks[k[1]][k[2]].append(x/y)
                    if all(len(table)==5 for table in blocks.values()):
                        rand=random.Random(20261216)
                        C=[list(t.values()) for t in blocks.values()]
                        boot=[]
                        for _ in range(2000):
                            sample=[]
                            for table in C:
                                for _ in range(len(table)):
                                    sample.extend(rand.choice(table))
                            boot.append(median(sample))
                        rec.update(ci_lo=quantile(boot,2.5),ci_hi=quantile(boot,97.5))
                out.append(rec)
    return out,rollup


def main(folder,stage):
    with (folder/'rounds.csv').open() as inp:
        rows=list(csv.DictReader(inp))
    out,roll=summarize(rows,stage)
    write_csv(folder/'paired.csv',out)
    write_csv(folder/'rollup.csv',roll)
    for r in roll:
        if r['scope'] not in ('workload','long'):
            continue
        print(r['scope'],r['variant'],r['n'],*(round(r[k],4) if r[k]!='' else '-' for k in
              ['goodput_gbps_median','fct_p99_ms_median','common_gbps_median','common_cpu_s_per_gib_median',
               'cpu_total_s','udp_rcvbuf','retry_pct']))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    add_stage_options(parser)
    parser.add_argument('--folder',type=Path)
    a=parser.parse_args()
    main(a.folder or HERE/('analysis'+suffix(a)),suffix(a))
