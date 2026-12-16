"""Summarize recovery evidence without inferring the physical location of each loss."""
import argparse
import csv
import gzip
from collections import defaultdict
from pathlib import Path
from analyze import HERE, add_stage_options, suffix
from audit import check, write_csv, quantile


def evidence(folder):
    with (folder/'rounds.csv').open() as data:
        rows={r['order']:r for r in csv.DictReader(data) if r['algorithm']=='hpcc'}
    by=defaultdict(list)
    with gzip.open(folder/'flows.csv.gz','rt') as data:
        for f in csv.DictReader(data):
            if f['order'] in rows:
                by[f['order']].append(f)
    traces=[]
    for n,r in rows.items():
        all_flows=by[n]
        unique=sum((int(f['bytes'])+1199)//1200 for f in all_flows)
        tx=sum(int(f['hpcc_tx_packets']) for f in all_flows)
        rx=sum(int(f['hpcc_rx_packets']) for f in all_flows)
        duplicate=sum(int(f['receiver_duplicates']) for f in all_flows)
        retries=int(r['retransmissions'])
        check(tx-unique==retries and rx-unique==duplicate and tx>=rx,'accounting',n)
        cdf=[f for f in all_flows if f['kind']=='cdf']
        slow=[f for f in cdf if float(f['fct_ms'])>=900]
        one=[f for f in cdf if int(f['bytes'])<=1200 and int(f['retx'])==1]
        traces.append(dict(order=n,variant=r['variant'],scenario=r['scenario'],dataset=r['dataset'],
                           seed=r['seed_or_repeat'],hop=r['bottleneck_hop'],udp_rcvbuf=int(r['udp_rcvbuf']),
                           original=unique,tx=tx,rx=rx,retries=retries,tx_minus_rx=tx-rx,duplicates=duplicate,
                           cdf=len(cdf),ge900ms=len(slow),ge900ms_retried=sum(int(f['retx'])>0 for f in slow),
                           one_seg_one_retry=len(one),at_45_65ms=sum(45<=float(f['fct_ms'])<65 for f in one),
                           p99=r['fct_p99_ms']))
    write_csv(folder/'recovery.csv',traces)
    summaries=[]
    for v in sorted({r['variant'] for r in traces}):
        for scope in ('long','workload'):
            records=[r for r in traces if r['variant']==v and (r['scenario']=='fairness')==(scope=='long')]
            for label in ('all','positive','zero'):
                filtered=[r for r in records if label=='all' or (r['udp_rcvbuf']>0)==(label=='positive')]
                if not filtered:
                    continue
                a=dict(scope=scope,variant=v,rcvbuf_errors=label,rounds=len(filtered))
                for key in ('udp_rcvbuf','original','tx','rx','retries','tx_minus_rx','duplicates','cdf',
                            'ge900ms','ge900ms_retried','one_seg_one_retry','at_45_65ms'):
                    a[key]=sum(r[key] for r in filtered)
                a['median_p99']=quantile([float(r['p99']) for r in filtered],50) if scope=='workload' else ''
                summaries.append(a)
    write_csv(folder/'recovery-summary.csv',summaries)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    add_stage_options(parser)
    parser.add_argument('--folder',type=Path)
    a=parser.parse_args()
    evidence(a.folder or HERE/('analysis'+suffix(a)))
