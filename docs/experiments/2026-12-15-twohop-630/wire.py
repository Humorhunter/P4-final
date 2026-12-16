"""After the benchmark, exercise all six pairs and independently verify the frames."""
import argparse
from itertools import permutations
from pathlib import Path
from types import SimpleNamespace
import json
import time
import csv

from probe import check, pair

HOSTS=(1,2,3)


def run(path):
    from control import session, DUAL, configure
    from link import Link,encode
    link=Link()
    for i in HOSTS:
        check(link.json(i,'info')==dict(worker=i),'wrong worker')
    with session(DUAL,17433) as (g,b):
        for profile in ('first','second'):
            here=path/profile
            here.mkdir(parents=True)
            shape=configure(g,b,profile,True)
            (here/'rates.json').write_bytes(encode(shape))
            for src,dst in permutations(HOSTS,2):
                token=int(time.time()*1000)
                dest=here/('%d-%d'%(src,dst))
                dest.mkdir()
                record=dict(token=token,src=src,dst=dst)
                link.json(dst,'probe',src,dst,token)
                for _ in range(40):
                    time.sleep(.05)
                    if link.json(dst,'status',token).get('ready'):
                        break
                else:
                    raise TimeoutError('receiver')
                link.json(src,'probe',src,dst,token)
                for host in (src,dst):
                    for _ in range(60):
                        time.sleep(.04)
                        status=link.json(host,'status',token)
                        if status.get('done'):
                            break
                    else:
                        raise TimeoutError('packet check')
                    record[host]=status
                    (dest/('h%d.jsonl'%host)).write_bytes(link.fetch(host,token,status))
                (dest/'exchange.json').write_bytes(encode(record))
                print('captured',profile,src,dst,token)


def verify(path):
    rows=[]
    for profile in ('first','second'):
        here=path/profile
        shape=json.loads((here/'rates.json').read_text())
        for src,dst in permutations(HOSTS,2):
            dest=here/('%d-%d'%(src,dst))
            record=json.loads((dest/'exchange.json').read_text())
            data=pair(SimpleNamespace(src=src,dst=dst,token=record['token'],count=8,
                                      file=dest/('h%d.jsonl'%src),peer=dest/('h%d.jsonl'%dst)))
            for i,slots in enumerate(data):
                r=dict(profile=profile,src=src,dst=dst,seq=i,ttl=62,checksums='valid',echo='identical')
                for hop,key in enumerate(([0,68,500,196][dst],131+dst),1):
                    q,depth,tx,ts,rate=slots[hop-1]
                    p=shape[str(key)]
                    check(rate==p['readback']['max_rate']*125==p['capacity_Bps'],'capacity')
                    for label,value in zip(('port','queue','cells','tx','ns','Bps'),
                                           (p['port'],q,depth,tx,ts,rate)):
                        r['hop%d_%s'%(hop,label)]=value
                rows.append(r)
    check(len(rows)==96,'packet pair count')
    with (path/'packet-pairs.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    print('VERIFIED',len(rows),'DATA and ACK pairs')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--run',action='store_true')
    p.add_argument('--path',type=Path,default=Path('wire'))
    a=p.parse_args()
    if a.run:
        run(a.path)
    verify(a.path)
