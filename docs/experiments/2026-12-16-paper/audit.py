"""Offline validation from each host's compressed logs. Python >= 3.8, no SDE."""
import argparse
from collections import Counter, defaultdict
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import statistics
import zlib

BASE=Path(__file__).resolve().parent
CC=('cubic','dctcp','hpcc')
HOSTS=(1,2,3)
SLOTS={1:('68','132'),2:('500','133'),3:('196','134')}
PERCENTILES=(50,95,99)


def check(ok,*details):
    if not ok:
        raise ValueError(details)


def sha(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def packed(file):
    return json.loads(zlib.decompress(file.read_bytes()))


def quantile(values,percent):
    values=sorted(values)
    check(values,'no observations')
    x=(len(values)-1)*percent/100
    i=int(x)
    return values[i]+(values[min(i+1,len(values)-1)]-values[i])*(x-i)


def group(row):
    return tuple(row[x] for x in ('scenario','dataset','seed_or_repeat','bottleneck_hop'))


def plan_rows():
    plans={}
    groups=defaultdict(dict)
    for r in csv.DictReader((BASE/'planned-rounds.csv').open()):
        n=int(r['order'])
        plan=BASE/'plans'/Path(r['source']).name
        check(n not in plans and sha(plan)==r['sha256'],n,'manifest')
        plans[n]=r
        groups[group(r)][r['algorithm']]=r['sha256']
    check(set(plans)==set(range(1,631)) and len(groups)==210,'schedule')
    for r in csv.DictReader((BASE/'crossing.csv').open()):
        n=int(r['order'])
        check(n not in plans and sha(BASE/r['source'])==r['sha256'] and r['scenario']=='crossing',
              'crossing input')
        plans[n]=r
        groups[group(r)][r['algorithm']]=r['sha256']
    check(set(plans)==set(range(1,646)) and len(groups)==215,'extended schedule')
    check(all(set(g)==set(CC) and len(set(g.values()))==1 for g in groups.values()),'input pairing')
    return plans


def read_inputs(row):
    records={}
    path=BASE/'plans'/Path(row['source']).name
    for line in path.read_text().splitlines():
        fid,a,b,n,off=line.split()
        i=int(fid)
        check(i not in records,'duplicate flow')
        kind='long' if row['scenario'] in ('fairness','crossing') else 'background' if i>300 else 'cdf'
        records[i]=dict(id=i,src=int(a),dst=int(b),bytes=int(n),offset_s=float(off),kind=kind)
    check(set(records)==set(range(1,int(row['flows'])+1)),'missing IDs')
    if row['scenario']=='burst':
        check(all(records[i]['bytes']==16*1024**2 for i in (301,302)),'background')
    return records


def read_raw(folder,row):
    marker=json.loads((folder/'ok.json').read_bytes())
    check(marker['order']==int(row['order']) and folder.name==marker['job'],'identity')
    check(set(marker['sha'])=={'meta.json','meter.z','h1.z','h2.z','h3.z'},'file set')
    for name,expected in marker['sha'].items():
        check(sha(folder/name)==expected,folder,name,'digest')
    m=json.loads((folder/'meta.json').read_bytes())
    samples=packed(folder/'meter.z')
    check(m['plan']==row and m['job']==marker['job'],'plan')
    check(len(samples['points'])==marker['samples'],'sample count')
    for d,slots in SLOTS.items():
        for hop,idx in enumerate(slots,1):
            p=m['profile'][idx]
            slow=(1000000,1500000,2000000)[d-1] if row['scenario']=='asymmetric' else 2000000
            if row['scenario']=='crossing':
                want=1000000 if idx in ('196','134') else 4000000
            else:
                want=slow if hop==int(row['bottleneck_hop']) else slow*2
            check(p['node']==((0x1000|d) if hop==1 else (0x3000|(d<<4))) and
                  p['crossing']==(row['scenario']=='crossing') and
                  m['caps'][p['code']-1]==p['capacity_Bps'],'mapping')
            rate=p['readback']['max_rate']
            check((p['dst'],p['hop'],p['want'])==(d,hop,want) and abs(rate/want-1)<.03,
                  'shaping',d,hop)
            check(p['cfg']['max_rate_enable'] and p['cfg']['scheduling_enable'] and
                  p['readback']['unit']=='BPS' and p['capacity_Bps']==rate*125,'capacity')
    files={}
    udp=Counter()
    for h in HOSTS:
        f=folder/('h%d.z'%h)
        d=samples['hosts'][str(h)]
        check(d['rc']==0 and d['sha']==sha(f) and d['bytes']==f.stat().st_size,'transfer')
        host=packed(f)
        a=host['meta']
        check(a['order']==int(row['order']) and a['host']==h and a['job']==folder.name and
              a['algorithm']==row['algorithm'] and a['rc']==0 and a['sha256']==row['sha256'],
              'worker',folder,h)
        check(abs(a['epoch']-m['epoch']-m['sync'][str(h)][1])<1e-6 and a['started']<a['epoch'],
              'worker clock')
        files[h]=host['files']
        check(a['cpu_s']>=0,'CPU clock')
        udp['cpu_s']+=a['cpu_s']
        if row['algorithm']=='hpcc':
            check(a['command'][-3:]==[str(m['rtt_us']),str(int(row['scenario']=='crossing')),
                                     ','.join(map(str,m['caps']))],'HPCC parameters')
        else:
            check(a['command'][4]==row['algorithm'],'TCP variant')
        for k in ('RcvbufErrors','SndbufErrors','InCsumErrors','NoPorts'):
            diff=a['udp_end'].get(k,0)-a['udp_begin'].get(k,0)
            check(diff>=0,'UDP counter reset')
            udp[k]+=diff
            udp['h%d_%s'%(h,k)]=diff
    return marker,m,samples,files,udp


def decode_tcp(row,flows,files):
    hosts={h:json.loads(f['tcp.json']) for h,f in files.items()}
    for h,v in hosts.items():
        check(not v['errors'] and v['ready']<0,'late or failed TCP')
        for field,role in (('tx','src'),('rx','dst')):
            check(set(map(int,v[field]))=={i for i,r in flows.items() if r[role]==h},'TCP IDs')
    for i,r in flows.items():
        s=hosts[r['src']]['tx'][str(i)]
        n,t=hosts[r['dst']]['rx'][str(i)]
        check(r['bytes']==s['ack']==n,'TCP byte mismatch')
        check(s['start']<=s['connected']<=s['first']<s['end'],'TCP timestamps')
        if row['algorithm']=='dctcp':
            check(s['ecn'] and s.get('enabled')==1,'DCTCP fallback')
        else:
            check(not s['ecn'],'CUBIC ECN enabled')
        check(s['retrans_bytes'] is not None,'missing retransmitted bytes')
        r.update(start_s=s['start'],first_s=s['first'],end_s=s['end'],received_s=t,
                 connect_ms=(s['connected']-s['start'])*1000,
                 retx=s['retrans'],retry_bytes=s['retrans_bytes'],int_samples=0,
                 tcp_ecn=int(s['ecn']),tcp_ecn_seen=int(s['ecn_seen']),receiver_duplicates='',
                 dctcp_alpha=s.get('alpha',''),hpcc_tx_packets='',hpcc_rx_packets='')
    return [point for h in HOSTS for point in hosts[h]['series']],None


def decode_hpcc(m,flows,files):
    rows={}
    seen=Counter()
    control=Counter()
    for h,f in files.items():
        check('DONE failures=0 invalid=0 send_errors=0' in f['run.log'],'HPCC status')
        rows[h]={int(r['id']):r for r in csv.DictReader(io.StringIO(f['hp-flows.csv']))}
        check(set(rows[h])=={i for i,r in flows.items() if h in (r['src'],r['dst'])},'HPCC IDs')
        for a in csv.DictReader(io.StringIO(f['hp-control.csv'])):
            i=int(a['id'])
            flow=flows[i]
            check(flow['src']==h,'trace sender')
            first=flow['dst'] if m['plan']['scenario']!='crossing' else {1:3,2:3,3:2}[i]
            check(int(a['path_word'])==0x2000+16*flow['dst']+first,'path identity')
            check(float(a['instant'])==max(float(a['u1']),float(a['u2'])) and
                  0<=float(a['weight'])<=1 and float(a['utilization'])>=0,'HPCC max/weight')
            if int(a['winner']):
                check(float(a['u'+a['winner']])==float(a['instant']),'bottleneck mismatch')
            for hop,idx in enumerate((SLOTS[first][0],SLOTS[flow['dst']][1]),1):
                check(int(a['cap%d_Bps'%hop])==m['profile'][idx]['capacity_Bps'],'INT rate',i,hop)
            seen[i]+=1
            if float(a['u1'])!=float(a['u2']):
                control[1 if float(a['u1'])>float(a['u2']) else 2]+=1
    for i,r in flows.items():
        s=rows[r['src']][i]
        a=rows[r['dst']][i]
        check(seen[i]>0 and int(s['int_samples'])>0,'no INT')
        check(all((int(z['src']),int(z['dst']),int(z['bytes']),z['status'])==
                  (r['src'],r['dst'],r['bytes'],'ok') for z in (s,a)),'HPCC endpoints')
        check(int(s['acked'])==r['bytes']==int(a['received']),'HPCC receipt')
        check(int(s['tx_packets'])-int(s['retransmissions'])==
              int(a['rx_packets'])-int(a['duplicates'])==(r['bytes']+1199)//1200,
              'HPCC unique segments')
        r.update(start_s=float(s['started']),first_s=float(s['started']),end_s=float(s['ended']),
                 received_s=float(a['ended']),connect_ms='',retx=int(s['retransmissions']),
                 retry_bytes=int(s['retrans_bytes']),int_samples=int(s['int_samples']),
                 tcp_ecn='',tcp_ecn_seen='',receiver_duplicates=int(a['duplicates']),
                 dctcp_alpha='',hpcc_tx_packets=int(s['tx_packets']),hpcc_rx_packets=int(a['rx_packets']))
    series=[]
    if len(flows) in (2,3):
        by_time=defaultdict(dict)
        for h,f in files.items():
            for r in csv.DictReader(io.StringIO(f['hp-series.csv'])):
                if flows[int(r['id'])]['dst']==h:
                    by_time[float(r['time_s'])][r['id']]=int(r['received_bytes'])
        series=sorted(by_time.items())
    return series,control


def long_metrics(series,flows):
    def estimate(fid,t):
        seq=[(time,v[str(fid)]) for time,v in series if str(fid) in v]
        for (t0,y0),(t1,y1) in zip(seq,seq[1:]):
            if t0<=t<=t1:
                check(y1>=y0 and t1>t0,'sample order')
                return y0+(y1-y0)*(t-t0)/(t1-t0),t1-t0
        raise ValueError(('uncovered fairness window',fid,t))
    shares=[]
    gaps=[]
    for i,r in flows.items():
        check(r['start_s']<1 and r['received_s']>5,'flow not active for common window')
        a,x=estimate(i,1)
        b,y=estimate(i,5)
        shares.append((b-a)*8/4e9)
        gaps.extend((x,y))
    return dict(h1_gbps=shares[0] if len(shares)==2 else '',h2_gbps=shares[1] if len(shares)==2 else '',
                through_gbps=shares[0] if len(shares)==3 else '',
                first_only_gbps=shares[1] if len(shares)==3 else '',
                second_only_gbps=shares[2] if len(shares)==3 else '',common_gbps=sum(shares),
                jain=sum(shares)**2/(len(shares)*sum(x*x for x in shares)),boundary_gap_ms=max(gaps)*1000)


def meter_rows(meta,samples,flows):
    # Sampling starts before the scheduled launch. Count each second-hop byte once.
    epoch=meta['epoch']
    end=max(r['end_s'] for r in flows.values())
    points=[((a+b)*.5e-9-epoch,(b-a)*1e-6,data) for a,b,data in samples['points']]
    check(points[0][0]<0 and points[-1][0]>=end,'measurement coverage',points[0][0],end,points[-1][0])
    left=max(i for i,p in enumerate(points) if p[0]<=0)
    right=next(i for i,p in enumerate(points) if p[0]>=end)
    span=points[right][0]-points[left][0]
    destinations={r['dst'] for r in flows.values()}
    totals=Counter()
    peak={1:[],2:[]}
    times=[]
    allrows=[]
    for j,(t,ms,data) in enumerate(points):
        active=0<=t<=end
        if active:
            for hop in (1,2):
                peak[hop].append(max(data[SLOTS[d][hop-1]][0] for d in destinations))
        if j:
            prev=points[j-1]
            times.append(t-prev[0])
            check(0<times[-1]<3,'register wrap risk',t,prev[0])
        for dst,idxs in SLOTS.items():
            for hop,idx in enumerate(idxs,1):
                q,water,drops,raw=data[idx]
                diff=(raw-prev[2][idx][3])%2**32 if j else 0
                if left<j<=right:
                    totals[idx]+=diff
                allrows.append(dict(time_s=round(t,7),read_ms=round(ms,4),dst=dst,hop=hop,
                                    active=int(active),idx=int(idx),q_cells=q,watermark_cells=water,
                                    drop_cumulative=drops,tx_register=raw,delta_bytes=diff,
                                    interval_s=round(times[-1],7) if j else ''))
    result=dict(samples=len(points),peak_observations=len(peak[1]),meter_s=span,
                sample_median_ms=statistics.median(times)*1000,max_gap_ms=max(times)*1000,
                read_p95_ms=quantile([p[1] for p in points],95),
                egress_gbps=sum(totals[v[1]] for v in SLOTS.values())*8e-9/span)
    for dst,idxs in SLOTS.items():
        for hop,idx in enumerate(idxs,1):
            key='h%d_hop%d_'%(dst,hop)
            result[key+'bytes']=totals[idx]
            result[key+'gbps']=totals[idx]*8e-9/span
            result[key+'kbps']=meta['profile'][idx]['readback']['max_rate']
    for hop,q in peak.items():
        for label,f in [('p95',lambda values:quantile(values,95)),('max',max)]:
            result['q%d_%s_cells'%(hop,label)]=f(q) if q else ''
    return result,allrows


def summarize(folder,plan):
    marker,m,samples,files,udp=read_raw(folder,plan)
    flows=read_inputs(plan)
    if plan['algorithm']=='hpcc':
        series,control=decode_hpcc(m,flows,files)
    else:
        series,control=decode_tcp(plan,flows,files)
    metrics={k:plan[k] for k in ('order','scenario','dataset','seed_or_repeat',
                                 'bottleneck_hop','algorithm','sha256')}
    metrics.update(job=folder.name,epoch=m['epoch'],attempt=int(folder.name.split('-')[1]),
                   cpu_s=udp['cpu_s'],rtt_us=m['rtt_us'],
                   sync_worst_min_rtt_ms=max(v[0] for v in m['sync'].values())*1000,
                   offset_spread_ms=(max(v[1] for v in m['sync'].values())-
                                     min(v[1] for v in m['sync'].values()))*1000)
    for r in flows.values():
        r['order']=plan['order']
        r['fct_ms']=(r['end_s']-r['start_s'])*1000
        r['data_ms']=(r['end_s']-r['first_s'])*1000
        r['launch_ms']=(r['start_s']-r['offset_s'])*1000
        check(r['fct_ms']>=r['data_ms']>0 and r['launch_ms']>-.1,'FCT or launch')
    data=list(flows.values())
    cdf=[r for r in data if r['kind']=='cdf']
    count=len(data)
    delivered=sum(r['bytes'] for r in data)
    check(count==marker['count'] and delivered==marker['bytes'],'marker mismatch')
    elapsed=max(r['end_s'] for r in data)-min(r['start_s'] for r in data)
    retx=sum(r['retx'] for r in data)
    hit=sum(r['retx']>0 for r in data)
    retry=sum(r['retry_bytes'] for r in data)
    metrics.update(flows=count,cdf=len(cdf),bytes=delivered,batch_s=elapsed,
                   goodput_gbps=delivered*8e-9/elapsed,affected=hit,affected_pct=100*hit/count,
                   cdf_affected=sum(r['retx']>0 for r in cdf),
                   retransmissions=retx,retx_per_gib=retx*2**30/delivered,
                   retry_bytes=retry,retry_pct=100*retry/delivered,
                   ecn_flows=sum(r['tcp_ecn']==1 for r in data),
                   int_samples=sum(r['int_samples'] for r in data),
                   u1_larger=control[1] if control else '',u2_larger=control[2] if control else '',
                   udp_rcvbuf=udp['RcvbufErrors'],udp_noports=udp['NoPorts'],
                   udp_sndbuf=udp['SndbufErrors'],udp_checksum=udp['InCsumErrors'])
    for h in HOSTS:
        metrics['h%d_rcvbuf'%h]=udp['h%d_RcvbufErrors'%h]
    for name in ['fct_ms','data_ms','connect_ms','launch_ms']:
        vals=[r[name] for r in cdf if r[name]!='']
        for pct in PERCENTILES:
            metrics[name.replace('_ms','_p%d_ms'%pct)]=quantile(vals,pct) if vals else ''
    for key in ['h1_gbps','h2_gbps','through_gbps','first_only_gbps','second_only_gbps',
                'common_gbps','jain','boundary_gap_ms']:
        metrics[key]=''
    if not cdf:
        metrics.update(long_metrics(series,flows))
    summary,points=meter_rows(m,samples,flows)
    metrics.update(summary)
    for p in points:
        p['order']=plan['order']
    return metrics,data,points


def write_csv(path,rows,fields=None):
    if not rows and not fields:
        raise ValueError('no rows '+str(path))
    fields=fields or list(rows[0])
    with path.open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=fields,lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def save_gz(path,rows):
    with gzip.GzipFile(str(path),'wb',compresslevel=6,mtime=0) as f:
        with io.TextIOWrapper(f,encoding='utf-8',newline='') as out:
            writer=csv.DictWriter(out,fieldnames=list(rows[0]),lineterminator='\n')
            writer.writeheader()
            writer.writerows(rows)


METRICS=('fct_p50_ms','fct_p95_ms','fct_p99_ms','data_p50_ms','data_p95_ms','data_p99_ms',
         'launch_p95_ms','goodput_gbps','egress_gbps','affected_pct','retx_per_gib','retry_pct',
         'q1_p95_cells','q2_p95_cells','q1_max_cells','q2_max_cells','common_gbps','jain')


def tables(rows,out,strict):
    strata=defaultdict(list)
    matched=defaultdict(dict)
    for r in rows:
        key=group(r)
        matched[key][r['algorithm']]=r
        strata[key[:2]+(key[3],r['algorithm'])].append(r)
    summary=[]
    for key,runs in sorted(strata.items()):
        if strict:
            seeds=[1,2,3,4,5] if key[0]=='crossing' else [11,22,33,44,55]
            check(sorted(int(v['seed_or_repeat']) for v in runs)==seeds,'seeds',key)
        record=dict(zip(('scenario','dataset','bottleneck_hop','algorithm'),key))
        record['repeats']=len(runs)
        for field in METRICS:
            v=[row[field] for row in runs if row[field]!='']
            for name,fn in [('min',min),('median',statistics.median),('max',max)]:
                record[field+'_'+name]=fn(v) if v else ''
        summary.append(record)
    pairs=[]
    for key,g in sorted(matched.items()):
        if set(g)!=set(CC):
            check(not strict,'incomplete',key)
            continue
        check(len({r['sha256'] for r in g.values()})==1 and
              len({r['bytes'] for r in g.values()})==1,'different inputs')
        for k in [k for k in g['hpcc'] if k.endswith('_kbps')]:
            check(len({r[k] for r in g.values()})==1,'different rate readbacks',key,k)
        record=dict(zip(('scenario','dataset','seed_or_repeat','bottleneck_hop'),key))
        record['sha256']=g['hpcc']['sha256']
        for algo in CC:
            record[algo+'_order']=g[algo]['order']
            for metric in METRICS:
                record[algo+'_'+metric]=g[algo][metric]
        for ref,other in [('cubic','dctcp'),('dctcp','hpcc'),('cubic','hpcc')]:
            for metric in ('fct_p99_ms','data_p99_ms','goodput_gbps','common_gbps'):
                x,y=g[ref][metric],g[other][metric]
                record[other+'_over_'+ref+'_'+metric]=y/x if x and y!='' else ''
        pairs.append(record)
    write_csv(out/'by_workload.csv',summary)
    if pairs:
        write_csv(out/'matched.csv',pairs)
    return len(pairs)


def run(root,out,partial):
    plans=plan_rows()
    out.mkdir(exist_ok=True,parents=True)
    success,failures,pending={},[],[]
    for folder in sorted(root.glob('r*-*')):
        if (folder/'ok.json').exists():
            n=int(folder.name.split('-')[0][1:])
            check(n not in success,'duplicate accepted attempt')
            success[n]=folder
        else:
            error=folder/'failure.txt'
            if not error.exists() and partial:
                pending.append(folder.name)
                continue
            failures.append(dict(job=folder.name,error=error.read_text().strip().splitlines()[-1]
                                 if error.is_file() else 'incomplete'))
    check(partial or set(success)==set(plans),'missing rounds',sorted(set(plans)-set(success)))
    summaries,flow_rows,queue_rows=[],[],[]
    for n,folder in sorted(success.items()):
        try:
            r,flows,series=summarize(folder,plans[n])
        except Exception as e:
            raise ValueError('audit failed '+folder.name) from e
        summaries.append(r)
        flow_rows.extend(flows)
        queue_rows.extend(series)
    count=tables(summaries,out,not partial)
    cdf=sum(r['cdf'] for r in summaries)
    if not partial:
        check((len(summaries),len(flow_rows),cdf,count)==(645,180345,180000,215),'totals')
        check(len({r['rtt_us'] for r in summaries})==1,'RTT changed during campaign')
    write_csv(out/'rounds.csv',summaries)
    write_csv(out/'failures.csv',failures,['job','error'])
    save_gz(out/'flows.csv.gz',flow_rows)
    save_gz(out/'queues.csv.gz',queue_rows)
    stats=dict(complete=not partial,rounds=len(summaries),matched=count,failed_attempts=len(failures),
               pending=pending,
               flows=len(flow_rows),cdf=cdf,bytes=sum(r['bytes'] for r in summaries),
               queue_rows=len(queue_rows),min_observations=min(r['peak_observations'] for r in summaries),
               max_gap_ms=max(r['max_gap_ms'] for r in summaries))
    (out/'audit.json').write_text(json.dumps(stats,sort_keys=True,indent=2)+'\n')
    print(json.dumps(stats))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--root',type=Path,default=BASE/'runs/session1/records')
    p.add_argument('--out',type=Path,default=BASE/'analysis')
    p.add_argument('--partial',action='store_true')
    a=p.parse_args()
    run(a.root,a.out,a.partial)
