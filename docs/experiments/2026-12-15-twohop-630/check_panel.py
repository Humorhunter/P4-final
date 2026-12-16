"""Cross-check live snapshots against the three hosts and the independent BFRT samples."""
import argparse
import csv
import io
import json
from pathlib import Path
from statistics import median
import audit

SIZE=2**30


def summarize(values):
    if not values:
        raise ValueError('no observations')
    return dict(samples=len(values), median=round(median(values),3),
                p95=round(audit.quantile(values,95),3),maximum=round(max(values),3))


def validate(folder,trace):
    frames=[json.loads(line) for line in trace.read_text().splitlines()]
    meta=json.loads((folder/'meta.json').read_bytes())
    plan=meta['plan']
    audit.check(plan['algorithm']=='hpcc' and int(plan['order'])==131,'unexpected case')
    marker,meter_meta,meter,files,_=audit.read_raw(folder,plan)
    audit.check(marker['count']==2 and marker['bytes']==SIZE*2,'transfer')
    actual=audit.read_inputs(plan)
    audit.decode_hpcc(meter_meta,actual,files)
    raw={}
    for host in (1,2,3):
        name='hp-series.csv' if host==3 else 'hp-control.csv'
        data=csv.DictReader(io.StringIO(files[host][name]))
        raw[host]={(s['time_s'],s['id']):s for s in data}
    points={round((a+b)*.5e-9-meta['epoch'],6):values for a,b,values in meter['points']}
    gaps=[]
    ages={'senders':[],'receivers':[],'switch':[]}
    seen={}
    nerrors=0
    matched=0
    for i,frame in enumerate(frames):
        t=frame['time_s']
        if i>0:
            delta=t-frames[i-1]['time_s']
            audit.check(delta>0,'nonmonotonic clock')
            gaps.append(delta*1000)
        nerrors+=len(frame['errors'])
        if frame['queue'] is not None:
            q=frame['queue_time_s']
            audit.check(points[round(q,6)][str(frame['queue_index'])]==frame['queue'],'queue snapshot',t)
            ages['switch'].append((t-q)*1000)
        for kind,field in [('senders','acked'),('receivers','received_bytes')]:
            for k,row in frame[kind].items():
                host=int(k) if kind=='senders' else 3
                audit.check(raw[host].get((row['time_s'],k))==row,'snapshot mismatch',t,kind,k)
                matched+=1
                ts=float(row['time_s'])
                value=int(row[field])
                last=seen.get((kind,k))
                if last:
                    audit.check(ts>=last[0] and value>=last[1],'backward progress')
                    if kind=='receivers' and ts>last[0]:
                        expected=(value-last[1])*8e-6/(ts-last[0])
                        audit.check(abs(frame['goodput_mbps'][k]-expected)<1e-5,'receiver goodput')
                if value<SIZE:
                    age=(t-ts)*1000
                    audit.check(age>=-10,'future sample')
                    ages[kind].append(age)
                seen[(kind,k)]=ts,value
    for kind in ('senders','receivers'):
        for k in ('1','2'):
            audit.check(seen[kind,k][1]==SIZE,'missing final sample',kind,k)
    return dict(job=marker['job'],source=frames[0].get('source','live'),frames=len(frames),
                matched_rows=matched,query_errors=nerrors,bytes=marker['bytes'],
                cadence_ms=summarize(gaps),
                sample_age_ms={k:summarize(v) for k,v in ages.items()},
                completed_at_s={k:seen['senders',k][0] for k in ('1','2')})


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path)
    p.add_argument('trace',type=Path)
    p.add_argument('--output',type=Path)
    args=p.parse_args()
    report=json.dumps(validate(args.folder,args.trace),indent=2)
    print(report)
    if args.output:
        args.output.write_text(report+'\n')
