"""Check raw host A/B evidence and compute same-window CPU and network metrics."""
import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import re
from statistics import median
import sys
from prepare import HERE, PREV, SUMS

sys.path.insert(0,str(PREV))
import audit  # The original receipt, INT, clock and meter checks are shared.
from audit import check, quantile, write_csv, save_gz

GROUP=('scenario','dataset','seed_or_repeat','bottleneck_hop')
VARIANTS=('fast','legacy','dctcp')
RX=('fast','spin','queue')
VALIDATION=('queue','legacy','dctcp')


def add_stage_options(parser):
    options=parser.add_mutually_exclusive_group()
    options.add_argument('--receive',action='store_true')
    options.add_argument('--validation',action='store_true')


def suffix(a):
    return '-validation' if a.validation else '-rx' if a.receive else ''
IO=('recv_calls','rx','ack_calls','ack_sent','data_in','tx_calls','blocked')


def schedule(receive=False,validation=False):
    sums=PREV/'SHA256SUMS'
    check(audit.sha(sums)==SUMS,'manifest')
    checks={line[66:]:line[:64] for line in sums.read_text().splitlines()}
    check(audit.sha(PREV/'audit.py')==checks['audit.py'],'decoder changed')
    rows={}
    plan='validation-rounds.csv' if validation else 'receive-rounds.csv' if receive else 'planned-rounds.csv'
    check(audit.sha(HERE/plan)==('3bca0cd7a22024b196147ffc4fa8e1639a884c62850229030d2a5b760b402650'
          if validation else 'd76ddf520b32426563ae0a26492c954e870ce72d00740c7737b6bfc6d4d6b7b7'
          if receive else '1e2f64c293a790c7338fc65cff6ccb47f566df380888726dcb4e7f6d205b7fad'),'schedule hash')
    with (HERE/plan).open() as source:
        for row in csv.DictReader(source):
            n=int(row['order'])
            path=PREV/'plans'/Path(row['source']).name
            check(n not in rows and audit.sha(path)==row['sha256'],'input',n)
            rows[n]=row
    check(sorted(rows)==list(range(1,631)),'schedule')
    groups=defaultdict(list)
    for row in rows.values():
        groups[audit.group(row)].append(row)
    check(len(groups)==210,'groups')
    for group,triple in groups.items():
        check(len(triple)==3 and {r['variant'] for r in triple}==set(VALIDATION if validation else RX if receive else VARIANTS) and
              len({r['sha256'] for r in triple})==1,'paired inputs',group)
    return rows


def interpolate(seq,t):
    # 只在有完整边界采样的区间内插值，不外推。
    for (a,x),(b,y) in zip(seq,seq[1:]):
        if a<=t<=b and b>a:
            return x+(t-a)/(b-a)*(y-x),b-a
    raise ValueError(('uncovered window',t,seq[0],seq[-1]))


def common_rate(points):
    rows=[p for p in points if p['dst']==3 and p['hop']==2]
    seq=[]
    sent=0
    for p in rows:
        sent+=p['delta_bytes']
        seq.append((p['time_s'],sent))
    lo,ga=interpolate(seq,1)
    hi,gb=interpolate(seq,5)
    return (hi-lo)*8/4e9,1000*max(ga,gb)


def host_metrics(folder,row,data,variant):
    hosts=[]
    for i in audit.HOSTS:
        raw=audit.packed(folder/('h%d.z'%i))
        m=raw['meta']
        log=raw['files']['run.log']
        argv=m['command']
        if variant=='dctcp':
            check(argv[2]=='tcp_replay.py' and argv[4]=='dctcp','TCP command',folder,i)
        else:
            exe='./hpcc' if variant=='legacy' else './hpcc_'+variant
            check(argv[0]==exe and len(argv)==6,'HPCC command',folder,i,argv)
        check(m['variant']==variant and Path(argv[5] if variant=='dctcp' else argv[2]).name==
              Path(row['source']).name,'plan or variant',folder,i)
        r=dict(order=int(row['order']),variant=variant,host=i,job=folder.name,**m['cpu'])
        r['cpu_s']=r['user']+r['system']
        r['rcvbuf_errors']=m['udp_end']['RcvbufErrors']-m['udp_begin']['RcvbufErrors']
        r['rcvbuf_bytes']='' if variant=='dctcp' else int(re.search(r'rcvbuf=(\d+)',log)[1])
        r['common_cpu_s']=r['cpu_boundary_ms']=''
        if row['scenario']=='fairness':
            seq=[(t,(u+s)/m['hz']) for t,u,s in m['cpu_ticks']]
            a,ga=interpolate(seq,1)
            b,gb=interpolate(seq,5)
            check(b>=a and b-a<(8.1 if variant=='queue' else 4.1),'cpu sample',i,a,b)
            r.update(common_cpu_s=b-a,cpu_boundary_ms=1000*max(ga,gb))
        r.update({k:'' for k in IO})
        r['peak_batches']=r['full_polls']=''
        if variant=='queue':
            q=dict((k,int(v)) for k,v in re.findall(r'(\w+)=(\d+)',re.search('^QUEUE .*',log,re.M)[0]))
            check(q['pending']==0 and q['enabled']==int(any(x['dst']==i for x in data)),
                  'queue status',folder,i)
            r['peak_batches']=q['peak_batches']
            r['full_polls']=q['full_polls']
        if variant not in ('legacy','dctcp'):
            vals=dict((k,int(v)) for k,v in re.findall(r'(\w+)=(\d+)',re.search('^IO .*',log,re.M)[0]))
            r.update({k:vals[k] for k in IO})
            received=sum(x['hpcc_rx_packets'] for x in data if x['dst']==i)
            check(r['ack_sent']==r['data_in']==received and r['tx_calls']==
                  sum(x['hpcc_tx_packets'] for x in data if x['src']==i),'IO receipts',folder,i)
        hosts.append(r)
    return hosts


def summarize(folder,row):
    metrics,flows,points=audit.summarize(folder,row)
    v=row['variant']
    metrics['variant']=v
    hosts=host_metrics(folder,row,flows,v)
    for k in ('user','system','voluntary','involuntary','cpu_s',*IO):
        metrics[k]=sum(h[k] for h in hosts) if hosts[0][k]!='' else ''
    metrics['cpu_s_per_gib']=metrics['cpu_s']*2**30/metrics['bytes']
    metrics['common_cpu_s']=metrics['common_cpu_s_per_gib']=''
    metrics['rx_cpu_s']=metrics['sender_cpu_s']=''
    metrics['common_egress_gbps']=metrics['payload_share']=''
    metrics['meter_boundary_ms']=metrics['cpu_boundary_ms']=''
    if row['scenario']=='fairness':
        egress,gap=common_rate(points)
        cpu=sum(h['common_cpu_s'] for h in hosts)
        rx=hosts[-1]['common_cpu_s']
        amount=metrics['common_gbps']*4e9/8
        metrics.update(common_cpu_s=cpu,common_cpu_s_per_gib=cpu*2**30/amount,
                       rx_cpu_s=rx,sender_cpu_s=cpu-rx,
                       common_egress_gbps=egress,payload_share=metrics['common_gbps']/egress,
                       meter_boundary_ms=gap,cpu_boundary_ms=max(h['cpu_boundary_ms'] for h in hosts))
    for r in flows:
        r['variant']=v
        n=r['bytes']
        r['size_bin']=r['kind'] if r['kind']!='cdf' else (
            'le100KiB' if n<=100*1024 else '100KiB-1MiB' if n<2**20 else
            '1-10MiB' if n<10*2**20 else 'ge10MiB')
        r['scheduled_ms']=r['fct_ms']+r['launch_ms']
    for label,n in [('large',2**20),('elephant',10*2**20)]:
        vals=[r['fct_ms'] for r in flows if r['kind']=='cdf' and r['bytes']>=n]
        metrics[label+'_count']=len(vals)
        metrics[label+'_p50_ms']=median(vals) if vals else ''
    metrics['scheduled_p99_ms']=''
    if metrics['cdf']:
        metrics['scheduled_p99_ms']=quantile([r['scheduled_ms'] for r in flows if r['kind']=='cdf'],99)
    return metrics,flows,hosts


def compare(records,all_flows,variants):
    by_group=defaultdict(dict)
    by_len=defaultdict(list)
    for row in records:
        group=audit.group(row)
        v=row['variant']
        check(v not in by_group[group],'duplicate',group,v)
        by_group[group][v]=row
    paired=[]
    for g,b in sorted(by_group.items()):
        if set(b)!=set(variants):
            continue
        p=dict(zip(GROUP,g))
        for v in variants:
            p[v+'_order']=b[v]['order']
            for k in ('fct_p50_ms','fct_p95_ms','fct_p99_ms','data_p99_ms','scheduled_p99_ms',
                      'goodput_gbps','egress_gbps','cpu_s','user','system','udp_rcvbuf','retry_pct',
                      'affected_pct','common_gbps','common_egress_gbps','common_cpu_s_per_gib',
                      'jain','large_p50_ms','elephant_p50_ms'):
                p[v+'_'+k]=b[v][k]
        paired.append(p)
        aligned={}
        for v in variants:
            for f in all_flows[int(b[v]['order'])]:
                i=f['id']
                if i not in aligned:
                    aligned[i]={}
                aligned[i][v]=f
        for i,side in aligned.items():
            check(set(side)==set(variants) and len({(a['bytes'],a['src'],a['dst'],a['offset_s'])
                  for a in side.values()})==1,'flow pairing',g,i)
            first=side[variants[0]]
            if first['kind']=='cdf':
                for length in [first['size_bin']]+(['ge1MiB'] if first['bytes']>=2**20 else []):
                    by_len[length].append(side)
    sizes=[]
    for length,items in sorted(by_len.items()):
        r=dict(size_bin=length,n=len(items))
        for v in variants:
            for metric in ['fct_ms','data_ms','scheduled_ms']:
                for pct in (50,95,99):
                    r[f'{v}_{metric}_p{pct}']=quantile([u[v][metric] for u in items],pct)
            if v!=variants[0]:
                ratios=[u[variants[0]]['fct_ms']/u[v]['fct_ms'] for u in items]
                r['ratio_to_'+v]=median(ratios)
                r['wins_vs_'+v]=sum(t<1 for t in ratios)
        sizes.append(r)
    return paired,sizes


def main(a):
    schedule_rows=schedule(a.receive,a.validation)
    by_order={}
    raw=a.records
    fail=[]
    for d in sorted(raw.glob('r*-*')):
        if not (d/'ok.json').is_file():
            if (d/'failure.txt').exists():
                fail.append(d.name)
            elif not a.partial:
                raise ValueError(('unfinished attempt',d))
            continue
        n=int(d.name[1:4])
        check(n not in by_order,'duplicate success',n)
        by_order[n]=d
    if not a.partial:
        check(set(by_order)==set(schedule_rows),'missing',set(schedule_rows)-set(by_order))
    rounds,flows,hosts=[],{},[]
    for n,d in sorted(by_order.items()):
        m,f,h=summarize(d,schedule_rows[n])
        rounds.append(m)
        flows[n]=f
        hosts.extend(h)
    pairs,sizes=compare(rounds,flows,VALIDATION if a.validation else RX if a.receive else VARIANTS)
    if not a.partial:
        check(len(pairs)==210,'pairs')
        check(sum(m['flows'] for m in rounds)==180300,'flow count')
        check(sum(m['bytes'] for m in rounds)==153854886960,'total bytes')
    a.out.mkdir(exist_ok=True,parents=True)
    for name,rows in [('rounds',rounds),('hosts',hosts),('matched',pairs),('size',sizes)]:
        if rows:
            write_csv(a.out/(name+'.csv'),rows)
    if not a.partial:
        save_gz(a.out/'flows.csv.gz',[r for lst in flows.values() for r in lst])
    result=dict(rounds=len(rounds),triples=len(pairs),failures=fail,complete=not a.partial,
                flows=sum(r['flows'] for r in rounds),bytes=sum(r['bytes'] for r in rounds),
                workers=len(hosts),variants=dict(Counter(r['variant'] for r in rounds)))
    print(result)
    (a.out/'audit.json').write_text(json.dumps(result,indent=2)+'\n')


if __name__=='__main__':
    args=argparse.ArgumentParser()
    args.add_argument('--records',type=Path)
    args.add_argument('--out',type=Path)
    add_stage_options(args)
    args.add_argument('--partial',action='store_true')
    a=args.parse_args()
    a.out=a.out or HERE/('analysis'+suffix(a))
    a.records=a.records or HERE/('runs/session'+(suffix(a) or '1')+'/records')
    main(a)
