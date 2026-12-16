"""Report the hop with larger instantaneous load in HPCC control samples."""
import argparse
import csv
import gzip
import io
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from audit import BASE, check, packed, write_csv

def scan(src, root):
    totals, detail = [], []
    for r in csv.DictReader((src/'rounds.csv').open()):
        if r['algorithm'] != 'hpcc':
            continue
        long = r['scenario'] in ('crossing','fairness')
        counts = defaultdict(Counter)
        for h in (1,2,3):
            f = packed(root/r['job']/('h%d.z'%h))['files']
            for v in csv.DictReader(io.StringIO(f['hp-control.csv'])):
                if long and not 1 <= float(v['time_s']) < 5:
                    continue
                u1, u2 = float(v['u1']), float(v['u2'])
                if int(v['winner']) == 0:
                    kind = 'baseline' if not int(v['resets']) else 'reset'
                elif u1 == u2:
                    kind = 'tie'
                else:
                    kind = 'first' if u1>u2 else 'second'
                    check(int(v['winner']) == (1 if u1>u2 else 2), 'winner')
                counts[int(v['id'])][kind] += 1
        check(len(counts)==int(r['flows']), 'flow coverage',r['job'])
        tags = {k:r[k] for k in ('order','scenario','bottleneck_hop','seed_or_repeat','dataset')}
        aggregate = Counter()
        for i, c in sorted(counts.items()):
            aggregate.update(c)
            detail.append(dict(**tags,flow=i,**stats(c)))
        if not long:
            check([aggregate[k] for k in ('first','second')]==
                  [int(r[k]) for k in ('u1_larger','u2_larger')],r['order'])
        totals.append(dict(**tags,**stats(aggregate)))
    write_csv(src/'hop-trace.csv',totals)
    with gzip.GzipFile(str(src/'hop-flows.csv.gz'),'wb',mtime=0) as gz:
        with io.TextIOWrapper(gz,encoding='utf-8',newline='') as out:
            w=csv.DictWriter(out,fieldnames=list(detail[0]),lineterminator='\n')
            w.writeheader()
            w.writerows(detail)
    for hop in ('1','2'):
        mixed=[r for r in totals if r['scenario']!='fairness' and r['bottleneck_hop']==hop]
        subset=[r['hop'+hop+'_fraction'] for r in mixed if r['first']+r['second']]
        if subset:
            print('mixed',hop,'usable',len(subset),'total',len(mixed),'median',median(subset))
    for i in (1,2,3):
        sel=[r['hop1_fraction'] for r in detail if r['scenario']=='crossing' and r['flow']==i]
        if sel:print('crossing',i,'median fraction on first hop',median(sel))

def stats(c):
    n=c['first']+c['second']
    rec={k:c[k] for k in ('first','second','baseline','reset','tie')}
    rec.update(hop1_fraction=c['first']/n if n else '',hop2_fraction=c['second']/n if n else '')
    return rec

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--src',type=Path,default=BASE/'analysis')
    p.add_argument('--root',type=Path,default=BASE/'runs/session1/records')
    a=p.parse_args()
    scan(a.src,a.root)
