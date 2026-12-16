"""Run a resumable set of numbered rows on the assigned P4-101 window."""
import argparse
import csv
import fcntl
import io
import json
from pathlib import Path
import sys
import time
import traceback
import zlib

from control import session, DUAL, Meter, require, configure, stats
from link import Link, digest, encode
from flow_panel import LivePanel

HOSTS=(1,2,3)
PLAN=Path('planned-rounds.csv')
ROWS={int(r['order']):r for r in csv.DictReader(PLAN.open())}


def preflight(link,out,live=False):
    metadata={}
    for i in HOSTS:
        r=link.json(i,'info')
        require(r['plan']==digest(PLAN.read_bytes()) and r['host']==i,'worker mismatch')
        if live:
            require(r.get('live_snapshot')==1,'redeploy live agent on H%d'%i)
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
                    require(r['ecn'] and r.get('enabled',1)==1,'DCTCP negotiation')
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
                for hop,idx in enumerate(([0,68,500,196][d],131+d),1):
                    require(int(r['cap%d_Bps'%hop])==profile[idx]['capacity_Bps'],'stale INT')
            require(seen=={fid for fid,v in expected.items() if v[0]==h},'control trace')
    require(tx==rx=={i:v[2] for i,v in expected.items()},'per-flow receipt mismatch')
    return dict(count=len(tx),bytes=sum(tx.values()))


def run(g,b,meter,link,row,folder,watch_flow=None):
    n=int(row['order'])
    if watch_flow is not None:
        require(n==131 and row['algorithm']=='hpcc' and watch_flow in (1,2),
                'live panel requires HPCC fairness order 131 and flow 1 or 2')
    folder.mkdir()
    job=folder.name
    shape=configure(g,b,'first' if row['bottleneck_hop']=='1' else 'second',
                    row['scenario']=='asymmetric')
    sync={i:link.sync(i) for i in HOSTS}
    require(max(v[0] for v in sync.values())<.010,'unreliable start clock')
    epoch=time.time()+.50
    meta=dict(job=job,plan=row,profile=shape,sync=sync,epoch=epoch,pre=stats(g,b))
    (folder/'meta.json').write_bytes(encode(meta))
    queue_idx=196 if row['bottleneck_hop']=='1' else 134
    panel=LivePanel(watch_flow,3-watch_flow,queue_idx) if watch_flow is not None else None
    op='start_live' if panel else 'start'
    starts={i:link.json(i,op,job,n,epoch+sync[i][1]) for i in HOSTS}
    points=[]
    desc={}
    queries=[]
    next_poll=epoch+.28
    next_sample=epoch-.12
    pending=set(HOSTS)
    latest_queue=None
    next_panel=epoch
    queue_time=None
    def show_panel():
        panel.poll(link,job)
        t=time.time()-epoch
        frame=panel.snapshot(t,latest_queue,queue_time)
        frame['terminal']=panel.render(t,latest_queue)
        with (folder.parent/'panel.jsonl').open('ab') as log:
            log.write(encode(frame)+b'\n')
        print('\033[H'+''.join(line+'\033[K\n' for line in frame['terminal'].splitlines())
              +'\033[J',end='',flush=True)
    if panel:
        print('\033[2J',end='',flush=True)
    while pending:
        now=time.time()
        require(now<epoch+110,'worker timeout')
        if now>=next_sample:
            sample=meter.read()
            points.append(sample)
            if panel:
                latest_queue=sample[2].get(queue_idx)
                queue_time=(sample[0]+sample[1])*.5e-9-epoch
            next_sample=now+.04
        if now>=next_poll:
            for i in sorted(pending):
                state=link.json(i,'status',job,timeout=.15)
                queries.append([time.time(),i,state['done']])
                if state['done']:
                    desc[i]=state
                    pending.remove(i)
            next_poll=now+.25
        if panel and now>=next_panel:
            show_panel()
            next_panel+=.25
            if next_panel<=time.time():
                next_panel=time.time()+.25
        wait=min(next_sample,next_poll,next_panel) if panel else min(next_sample,next_poll)
        time.sleep(max(0,min(.04,wait-time.time())))
    points.append(meter.read())
    if panel:
        sample=points[-1]
        latest_queue=sample[2].get(queue_idx)
        queue_time=(sample[0]+sample[1])*.5e-9-epoch
        show_panel()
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
    if a.watch_flow is not None:
        require(a.orders==[131] and a.watch_flow in (1,2),
                '--watch-flow is supported for one order: 131 and flow ID 1 or 2')
        require(sys.stdout.isatty(),'--watch-flow requires an interactive tmux terminal')
    root=Path('runs')/a.window
    require((root/'first.json').is_file() and not (root/'finish').exists(),'window closed')
    demo=a.watch_flow is not None
    run_id=time.time_ns()
    output=root/'demo'/str(run_id) if demo else root/'records'
    output.mkdir(exist_ok=True,parents=True)
    link=Link()
    with (root/'campaign.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        preflight(link,(output if demo else root)/('preflight-%d.json'%time.time_ns()),demo)
        with session(DUAL,16453) as (g,b):
            meter=Meter(g,b)
            failures=0
            for n in (a.orders or list(range(1,631))):
                if (root/'pause').exists() or (root/'finish').exists():
                    print('paused before',n)
                    break
                row=ROWS[n]
                prefix='r%03d-'%n
                if a.watch_flow is None and list(output.glob(prefix+'*/ok.json')):
                    continue
                attempt=run_id if demo else len(list(output.glob(prefix+'*')))+1
                folder=output/(prefix+str(attempt))
                print('START',time.strftime('%FT%T'),folder.name,row['scenario'],row['dataset'],
                      row['seed_or_repeat'],row['bottleneck_hop'],row['algorithm'],flush=True)
                try:
                    result=run(g,b,meter,link,row,folder,a.watch_flow)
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
    if demo:
        print('DEMO SAVED',output,flush=True)
    else:
        print('SAVED',len(list(output.glob('r*/ok.json'))),'of',len(ROWS),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('window')
    p.add_argument('orders',nargs='*',type=int)
    p.add_argument('--stop-on-error',action='store_true')
    p.add_argument('--watch-flow',type=int)
    main(p.parse_args())
