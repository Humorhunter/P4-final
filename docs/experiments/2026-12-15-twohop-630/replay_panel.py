"""Replay recorded live frames, or reconstruct snapshots from an audited 131 archive."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import time

from flow_panel import LivePanel


def frames_from_raw(root, target, step=.25, window=.25, terminal=True):
    """Drive exactly the live reader on a file growing according to recorded timestamps."""
    import audit
    saved=sys.argv
    try:
        sys.argv=['agent.py','1']
        from agent import latest_snapshot
    finally:
        sys.argv=saved
    meta=json.loads((root/'meta.json').read_bytes())
    if int(meta['plan']['order'])!=131 or meta['plan']['algorithm']!='hpcc':
        raise ValueError('requires saved HPCC fairness case 131')
    _,_,samples,files,_=audit.read_raw(root,meta['plan'])
    idx=196 if int(meta['plan']['bottleneck_hop'])==1 else 134
    series=[((a+b)*.5e-9-meta['epoch'],v[str(idx)]) for a,b,v in samples['points']]
    panel=LivePanel(target,3-target,idx)
    with tempfile.TemporaryDirectory() as tmp:
        paths={}
        pending={}
        for host,name in panel.WATCHES:
            p=paths[host]=Path(tmp)/str(host)
            header,*lines=files[host][name].splitlines(keepends=True)
            p.write_text(header)
            pending[host]=list(reversed([(float(l.split(',',1)[0]),l) for l in lines]))
        class Recorded:
            def json(self,h,op,*args,**kw):
                assert op=='latest'
                data,stats=latest_snapshot(paths[h],{1,2} if h==3 else {h},window)
                return dict(data=data,stats=stats)
        link=Recorded()
        t=0
        while t<=series[-1][0]+step:
            for h,seq in pending.items():
                with paths[h].open('a') as stream:
                    while seq and seq[-1][0]<=t:
                        stream.write(seq.pop()[1])
            panel.poll(link,'replay')
            qt,sample=next((pair for pair in reversed(series) if pair[0]<=t),(None,None))
            frame=panel.snapshot(t,sample,qt)
            if terminal:
                frame['terminal']=panel.render(t,sample)
            frame['source']='archived'
            yield frame
            t+=step


def play(frames,speed):
    start=time.monotonic()
    for row in frames:
        time.sleep(max(0,start+row['time_s']/speed-time.monotonic()))
        prefix='HISTORICAL TRACE' if row.get('source')=='archived' else 'RECORDED LIVE PANEL'
        print('\033[H'+prefix+'\033[K\n'+'\033[K\n'.join(row['terminal'].splitlines())+'\033[J',flush=True)


if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument('source',type=Path,help='captured panel.jsonl or audited r131-N directory')
    a.add_argument('--export',type=Path)
    a.add_argument('--speed',type=float,default=1)
    a.add_argument('--target',type=int,choices=(1,2),default=1)
    a.add_argument('--step',type=float,default=.25,help='replay frame interval in seconds')
    a.add_argument('--window',type=float,default=.25,help='INT aggregation window in seconds')
    a.add_argument('--no-terminal',action='store_true',help='omit rendered terminal text')
    opt=a.parse_args()
    if opt.step<=0 or opt.window<=0:
        a.error('step and window must be positive')
    frames=(frames_from_raw(opt.source,opt.target,opt.step,opt.window,not opt.no_terminal) if opt.source.is_dir() else
            (json.loads(line) for line in opt.source.read_text().splitlines()))
    if opt.export:
        with opt.export.open('w') as dest:
            for f in frames:
                print(json.dumps(f,separators=(',',':')),file=dest)
    else:
        if opt.speed<=0:
            a.error('speed must be positive')
        play(frames,opt.speed)
