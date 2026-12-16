"""Independent raw frames for all six directions and crossing, before any timed run."""
import json
import math
import re
import time
import zlib
import argparse
from pathlib import Path
from types import SimpleNamespace
import probe

def pairs(mode):
    return [(i,j) for i in range(1,4) for j in range(1,4) if i!=j and (mode!='both' or i<j)]

def sizes(link,src,dst,token):
    for mode,h in [('recv',dst),('send',src)]:
        answer=link.json(h,'probe','wire',mode,src,dst,token,timeout=.8)
        if not answer.startswith('READY'):raise RuntimeError(answer)
    for h,name in ((src,'left'),(dst,'right')):
        for _ in range(100):
            n=link.json(h,'probe','done')
            if n:break
            time.sleep(.04)
        if not n:raise TimeoutError(str((token,h)))
        data=b''.join(bytes.fromhex(link.json(h,'probe','chunk',i)) for i in range(0,n,600))
        assert len(data)==n
        (Path('wire')/('%d-%s.jsonl'%(token,name))).write_bytes(zlib.decompress(data))

def check_one(profile,src,dst,token,mode):
    data=probe.pair(SimpleNamespace(src=src,dst=dst,token=token,count=16,
        file=Path('wire/%d-left.jsonl'%token),peer=Path('wire/%d-right.jsonl'%token)))
    a=dst
    if mode=='both' and (src,dst)==(1,2):a=3
    if mode=='both' and (src,dst)==(2,3):a=2
    for row in data:
        for hop,idx in enumerate(([0,68,500,196][a],131+dst)):
            assert row[hop][0]==0x2000+dst*16+a
            assert row[hop][4]==profile[str(idx)]['code']
    return len(data)

def main(live):
    root=Path('wire')
    if live:
        from control import session,DUAL,configure
        from link import Link,encode
        class WireLink(Link):
            def json(self,h,*args,**kw):
                result=json.loads(self.send(h,encode(args),**kw))
                if isinstance(result,dict) and 'error' in result:
                    raise RuntimeError((h,result['error']))
                return result
        link=WireLink()
        root.mkdir(exist_ok=True)
        with session(DUAL,16211) as (g,b):
            for mode in ['first','second','both']:
                prof=configure(g,b,mode)
                for src,dst in pairs(mode):
                    token=time.time_ns()
                    sizes(link,src,dst,token)
                    p=root/('%s-%d-%d.json'%(mode,src,dst))
                    p.write_text(json.dumps(dict(profile=prof,token=token,src=src,dst=dst),indent=2)+'\n')
                    check_one(json.loads(p.read_text())['profile'],src,dst,token,mode)
            configure(g,b,'first')
        p=Path('runs/calibration.json')
        if not p.exists():
            reports={}; avgs=[]
            for i,j in pairs('first'):
                log=link.json(i,'probe','rtt',j,timeout=5)
                avg=float(re.search(r'= [0-9.]+/([0-9.]+)/',log).group(1))*1000
                reports[str(i)+str(j)]=dict(log=log,avg_us=avg)
                avgs.append(avg)
            rtt=math.ceil(max(avgs)*1.1/10)*10
            assert 10<=rtt<=1000
            p.write_text(json.dumps(dict(rtt_us=rtt,pairs=reports),indent=2)+'\n')
            print('CALIBRATED',rtt,'us',avgs)
    count=0
    for mode in ('first','second','both'):
        for i,j in pairs(mode):
            m=json.loads((root/('%s-%d-%d.json'%(mode,i,j))).read_text())
            count+=check_one(m['profile'],i,j,m['token'],mode)
    print('PAIRED',count,'verified on both ends')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--run',action='store_true')
    main(p.parse_args().run)
