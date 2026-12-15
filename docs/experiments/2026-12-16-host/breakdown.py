"""Compare useful throughput and measured H3 egress in the same 1-5 s window."""
import argparse
from pathlib import Path
from statistics import mean
from collections import defaultdict
import csv
from analyze import HERE
from audit import check,write_csv


def breakdown(folder):
    cells=defaultdict(dict)
    with (folder/'rounds.csv').open() as stream:
        for r in csv.DictReader(stream):
            if r['scenario']=='fairness':
                cells[(r['bottleneck_hop'],r['seed_or_repeat'])][r['variant']]=r
    check(len(cells)==10,'long pairs')
    delta=[]
    for (hop,repeat),g in sorted(cells.items()):
        for a,b in [('dctcp','legacy'),('dctcp','queue'),('queue','legacy')]:
            # G=R*f，使用两个交换次序的均值，避免把交叉项完全归在某一侧。
            ra,rb=(float(g[v]['common_egress_gbps'])*1000 for v in (a,b))
            fa,fb=(float(g[v]['payload_share']) for v in (a,b))
            total=ra*fa-rb*fb
            rate=(ra-rb)*(fa+fb)/2
            share=(ra+rb)*(fa-fb)/2
            check(abs(total-rate-share)<1e-6,'identity',hop,repeat)
            delta.append(dict(hop=hop,repeat=repeat,a=a,b=b,order_a=g[a]['order'],order_b=g[b]['order'],
                              gap_mbps=total,egress_mbps=rate,fraction_mbps=share))
    write_csv(folder/'long-breakdown.csv',delta)
    for a,b in [('dctcp','legacy'),('dctcp','queue'),('queue','legacy')]:
        items=[r for r in delta if (r['a'],r['b'])==(a,b)]
        print(a,b,*(round(mean(row[k] for row in items),2)
                    for k in ('gap_mbps','egress_mbps','fraction_mbps')))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--folder',type=Path,default=HERE/'analysis-validation')
    breakdown(parser.parse_args().folder)
