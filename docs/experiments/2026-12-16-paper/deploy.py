"""Bundle inputs or deliver the exact checksum-pinned bundle to H1-H3."""
import argparse
import json
from pathlib import Path
import zlib

from link import Link, digest, encode, CHUNK

def bundle(probe=False):
    if probe:
        names=['link.py','tcp_replay.py','ce_host.py']
        return zlib.compress(encode({n:Path(n).read_text() for n in names}),9)
    files = ['planned-rounds.csv','link.py','agent.py','tcp_replay.py','hpcc_630.cpp',
             'hpcc_fast.cpp','receive_queue.cpp','calibrate.py','test_paper.cpp','crossing.csv','probe.py']
    files += sorted(str(f) for f in Path('plans').glob('*.tsv'))
    return zlib.compress(encode({n:Path(n).read_text() for n in files}),9)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--probe',action='store_true')
    p.add_argument('hosts',type=int,nargs='*')
    a=p.parse_args()
    data=bundle(a.probe)
    print(len(data),digest(data),flush=True)
    if a.hosts:
        link=Link()
    for i in a.hosts:
        st=json.loads(link.send(i,b'?'))
        print('H',i,st,flush=True)
        for pos in range(st['size'],len(data),CHUNK):
            d=data[pos:pos+CHUNK]
            result=json.loads(link.send(i,b'+'+pos.to_bytes(4,'big')+d))
            assert result['size']==pos+len(d)
        status=json.loads(link.send(i,b'!',timeout=.7))
        assert status['ready']
        print('verified',i,status,flush=True)
