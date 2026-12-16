"""Capture CE and ECE on a dedicated H3 TCP test after all benchmark workers have exited."""
import argparse
from collections import Counter
import csv
import json
import re
import struct
import time
from pathlib import Path
import zlib
from link import Link,digest,encode

def run(path,job,link,g,b,configure,Meter):
    root=path/('test-%02d'%job)
    root.mkdir()
    mode=['first','second'][((job-1)//2)%2]
    shape=configure(g,b,mode)
    meter=Meter(g,b)
    sync={h:link.sync(h) for h in (1,2,3)}
    assert max(rtt for rtt,_ in sync.values())<.010
    print('START',job,mode,'cubic' if job%2 else 'dctcp',flush=True)
    epoch=time.time()+1.3
    for h in (3,2,1):
        assert link.json(h,'test',job,epoch+sync[h][1],timeout=1)['test']==job
    points=[]
    state={}
    while len(state)<3 and time.time()<epoch+25:
        points.append(meter.read())
        if time.time()>epoch+.4 and len(points)%8==0:
            for h in (1,2,3):
                if h in state:continue
                a=link.json(h,'status',job,timeout=2.)
                if a['done']: state[h]=a
        time.sleep(.005)
    assert len(state)==3
    for h,desc in state.items():
        (root/('h%d.z'%h)).write_bytes(link.fetch(h,job,desc))
    (root/'capture.json').write_bytes(encode(dict(job=job,mode=mode,epoch=epoch,sync=sync,hosts=state,
        profile=shape,points=points)))
    print('CAPTURED',job,len(points),state[3]['bytes'],flush=True)

def frames(raw):
    fmt={b'\xd4\xc3\xb2\xa1':'<',b'\xa1\xb2\xc3\xd4':'>',
         b'\x4d\x3c\xb2\xa1':'<',b'\xa1\xb2\x3c\x4d': '>'}[raw[:4]]
    assert struct.unpack_from(fmt+'I',raw,20)[0]==1
    pos=24
    while pos<len(raw):
        sec,sub,size,length=struct.unpack_from(fmt+'4I',raw,pos)
        pos+=16
        assert size<=96 and pos+size<=len(raw)
        yield raw[pos:pos+size]
        pos+=size

def check(folder):
    m=json.loads((folder/'capture.json').read_bytes())
    job=m['job']
    algo='cubic' if job%2 else 'dctcp'
    data={}
    for h in (1,2,3):
        raw=(folder/('h%d.z'%h)).read_bytes()
        assert digest(raw)==m['hosts'][str(h)]['sha']
        r=json.loads(zlib.decompress(raw))
        assert r['rc']==0 and not r['tcp']['errors'] and r['cmd'][4]==algo
        data[h]=r
    tx={k:v for h in (1,2) for k,v in data[h]['tcp']['tx'].items()}
    assert len(tx)==4 and set(tx)==set(data[3]['tcp']['rx'])
    for k,v in tx.items():
        assert v['ack']==data[3]['tcp']['rx'][k][0]==33554432
        assert bool(v['ecn'])==(algo=='dctcp')
        if algo=='dctcp':assert v['enabled']==1
    stats=Counter()
    for buf in frames(bytes.fromhex(data[3]['capture'])):
        assert buf[12:14]==b'\x08\x00' and buf[23]==6
        offset=14+4*(buf[14]&15)
        sport,dport=struct.unpack_from('!HH',buf,offset)
        flags=buf[offset+13]
        size=int.from_bytes(buf[16:18],'big')-(offset-14)-4*(buf[offset+12]>>4)
        if flags&2:continue
        if dport==35000+job and size>0:
            assert buf[22]==62
            stats['data']+=1
            stats[['NotECT','ECT1','ECT0','CE'][buf[15]&3]]+=1
        if sport==35000+job and flags&16:
            stats['acks']+=1
            if flags&64:stats['ECE']+=1
    drops=int(re.search(r'(\d+) packets? dropped by kernel',data[3]['dump'])[1])
    assert stats['data']==sum(stats[k] for k in ('NotECT','ECT0','ECT1','CE'))
    assert stats['data']>0 and stats['acks']>0
    if algo=='dctcp':assert min(stats['ECT0']+stats['ECT1'],stats['CE'],stats['ECE'])>0
    else:assert not(stats['CE'] or stats['ECE'] or stats['ECT0'] or stats['ECT1'])
    ans=dict(order=job,mode=m['mode'],algorithm=algo,sniffer_drops=drops)
    ans.update({k:stats[k] for k in ['data','NotECT','ECT0','ECT1','CE','acks','ECE']})
    for idx in ['196','134']:
        ans['peak_'+idx]=max(row[idx][0] for a,b,row in m['points'])
    print(ans,flush=True)
    return ans

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--run',action='store_true')
    p.add_argument('--path',type=Path,default=Path('evidence/ce'))
    p.add_argument('--jobs',type=int,nargs='+',default=[1,2,3,4])
    a=p.parse_args()
    if a.run:
        from control import session,configure,DUAL,Meter
        a.path.mkdir(exist_ok=True,parents=True)
        link=Link()
        assert all(link.json(h,'info')['probe']==h for h in (1,2,3))
        with session(DUAL,17351) as (g,b):
            for job in a.jobs:
                run(a.path,job,link,g,b,configure,Meter)
    rows=[check(f) for f in sorted(a.path.glob('test-*')) if (f/'capture.json').exists()]
    assert len({(r['mode'],r['algorithm']) for r in rows})==4
    with (a.path/'ce.csv').open('w',newline='') as o:
        writer=csv.DictWriter(o,list(rows[0]),lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
