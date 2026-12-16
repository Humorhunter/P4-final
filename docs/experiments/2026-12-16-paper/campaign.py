"""Run a resumable set of numbered rows on the assigned P4-101 window."""
import argparse
import csv
import fcntl
import io
import json
from pathlib import Path
import time
import traceback
import zlib

from control import session, DUAL, Meter, require, configure, stats
from link import Link, digest, encode

HOSTS=(1,2,3)
PLAN=Path('planned-rounds.csv')
ROWS={int(r['order']):r for r in csv.DictReader(PLAN.open())}
ROWS.update({int(r['order']):r for r in csv.DictReader(Path('crossing.csv').open())})


def preflight(link,out):
    metadata={}
    for i in HOSTS:
        r=link.json(i,'info')
        require(r['plan']==digest(PLAN.read_bytes()) and r['host']==i,'worker mismatch')
        require(r['cross']==digest(Path('crossing.csv').read_bytes()) and r['unit'].startswith('PASS '),'build')
        metadata[i]=dict(info=r)
        for j in HOSTS:
            if i!=j:
                ping=link.json(i,'ping',j,timeout=3)
                metadata[i]['to%d'%j]=ping
                require(ping['rc']==0 and ping['out'].count('ttl=62')==2,'ping '+str(ping))
    require(len(set(e['info']['binary'] for e in metadata.values()))==1,'different builds')
    out.write_bytes(encode(metadata))
    print('VERIFIED all 6 host pairs with TTL 62, same plans and binary',flush=True)


def validate(row,desc,archive,profile):
    tcp=row['algorithm']!='hpcc'
    expected={}
    path=Path('plans')/Path(row['source']).name
    require(digest(path.read_bytes())==row['sha256'],'plan changed')
    for line in path.read_text().splitlines():
        i,src,dst,n,off=line.split()
        expected[i]=(int(src),int(dst),int(n))
    require(len(expected)==int(row['flows']),'count mismatch')
    tx,rx={},{}
    for h in HOSTS:
        a=json.loads(zlib.decompress(archive[h]))
        f=a['files']
        m=a['meta']
        require(m['order']==int(row['order']) and m['host']==h and m['sha256']==row['sha256']
                and m['algorithm']==row['algorithm'],'round mismatch')
        require(m['rc']==desc[h]['rc']==0,'host %d: '%h+f['run.log'][-360:])
        if tcp:
            payload=json.loads(f['tcp.json'])
            require(not payload['errors'] and payload['ready']<0,'TCP startup')
            for fid,r in payload['tx'].items():
                require(expected[fid][0]==h,'TCP sender')
                if row['algorithm']=='dctcp':
                    require(r['ecn'] and r.get('enabled')==1,'DCTCP negotiation')
                else:
                    require(not r['ecn'],'CUBIC ECN negotiation')
                tx[fid]=r['ack']
            for fid,r in payload['rx'].items():
                require(expected[fid][1]==h,'TCP receiver')
                rx[fid]=r[0]
        else:
            for r in csv.DictReader(io.StringIO(f['hp-flows.csv'])):
                fid=r['id']
                src,dst,n=expected[fid]
                require(r['status']=='ok' and int(r['bytes'])==n,'HPCC delivery')
                if h==src:
                    tx[fid]=int(r['acked'])
                    require(int(r['int_samples'])>0,'missing INT')
                else:
                    require(h==dst,'HPCC receiver')
                    rx[fid]=int(r['received'])
            seen=set()
            for r in csv.DictReader(io.StringIO(f['hp-control.csv'])):
                d=expected[r['id']][1]
                seen.add(r['id'])
                first=d
                if row['scenario']=='crossing':
                    first={1:3,2:3,3:2}[int(r['id'])]
                require(int(r['path_word'])==0x2000+d*16+first,'INT path')
                for hop,idx in enumerate(([0,68,500,196][first],131+d),1):
                    require(int(r['cap%d_Bps'%hop])==profile[idx]['capacity_Bps'],'stale INT')
            require(seen=={fid for fid,v in expected.items() if v[0]==h},'control trace')
    require(tx==rx=={i:v[2] for i,v in expected.items()},'per-flow receipt mismatch')
    return dict(count=len(tx),bytes=sum(tx.values()))


def run(g,b,meter,link,row,folder):
    n=int(row['order'])
    folder.mkdir()
    job=folder.name
    shape=configure(g,b,{'1':'first','2':'second','both':'both'}[row['bottleneck_hop']],
                    row['scenario']=='asymmetric')
    codes={v['code']:v['capacity_Bps'] for v in shape.values()}
    caps=[codes[k] for k in range(1,len(codes)+1)]
    rtt=json.loads(Path('runs/calibration.json').read_text())['rtt_us']
    sync={i:link.sync(i) for i in HOSTS}
    require(max(v[0] for v in sync.values())<.010,'unreliable start clock')
    epoch=time.time()+.50
    meta=dict(job=job,plan=row,profile=shape,sync=sync,epoch=epoch,pre=stats(g,b),rtt_us=rtt,caps=caps)
    (folder/'meta.json').write_bytes(encode(meta))
    starts={i:link.json(i,'start',job,n,epoch+sync[i][1],rtt,caps) for i in HOSTS}
    points=[]
    desc={}
    queries=[]
    next_poll=epoch+.28
    next_sample=epoch-.12
    pending=set(HOSTS)
    while pending:
        now=time.time()
        require(now<epoch+110,'worker timeout')
        if now>=next_sample:
            points.append(meter.read())
            next_sample=now+.04
        if now>=next_poll:
            for i in sorted(pending):
                state=link.json(i,'status',job,timeout=.15)
                queries.append([time.time(),i,state['done']])
                if state['done']:
                    desc[i]=state
                    pending.remove(i)
            next_poll=now+.25
        time.sleep(max(0,min(.04,next_sample-time.time(),next_poll-time.time())))
    points.append(meter.read())
    snapshot=dict(post=stats(g,b),starts=starts,hosts=desc,queries=queries,points=points)
    (folder/'meter.z').write_bytes(zlib.compress(encode(snapshot)))
    archive={}
    for i in HOSTS:
        data=link.fetch(i,job,desc[i])
        (folder/('h%d.z'%i)).write_bytes(data)
        archive[i]=data
    delivered=validate(row,desc,archive,shape)
    require(len(points)>=3,'no meter series')
    checks={p.name:digest(p.read_bytes()) for p in folder.iterdir()}
    result=dict(order=n,job=job,at=time.time(),samples=len(points),sha=checks,**delivered)
    (folder/'ok.json').write_bytes(encode(result))
    return result


def main(a):
    root=Path('runs')/a.window
    require((root/'first.json').is_file() and not (root/'finish').exists(),'window closed')
    output=root/'formal'
    output.mkdir(exist_ok=True)
    link=Link()
    with (root/'campaign.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        preflight(link,root/('preflight-%d.json'%time.time_ns()))
        with session(DUAL,16453) as (g,b):
            meter=Meter(g,b)
            failures=0
            for n in (a.orders or list(range(1,646))):
                if (root/'pause').exists() or (root/'finish').exists():
                    print('paused before',n)
                    break
                row=ROWS[n]
                prefix='r%03d-'%n
                if list(output.glob(prefix+'*/ok.json')):
                    continue
                attempt=len(list(output.glob(prefix+'*')))+1
                folder=output/(prefix+str(attempt))
                print('START',time.strftime('%FT%T'),folder.name,row['scenario'],row['dataset'],
                      row['seed_or_repeat'],row['bottleneck_hop'],row['algorithm'],flush=True)
                try:
                    result=run(g,b,meter,link,row,folder)
                    print('OK',folder.name,result['count'],result['bytes'],result['samples'],flush=True)
                    failures=0
                except Exception:
                    detail=traceback.format_exc()
                    (folder/'failure.txt').write_text(detail)
                    print('FAIL',folder.name,detail,flush=True)
                    failures+=1
                    if not (folder/'h3.z').is_file() or failures>=2 or a.stop_on_error:
                        raise
                time.sleep(.15)
    print('SAVED',len(list(output.glob('r*/ok.json'))),'of',len(ROWS),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('window')
    p.add_argument('orders',nargs='*',type=int)
    p.add_argument('--stop-on-error',action='store_true')
    main(p.parse_args())
