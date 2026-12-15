"""Bundle inputs or deliver the exact checksum-pinned bundle to H1-H3."""
import argparse
import json
from pathlib import Path
import zlib

from link import Link, digest, encode, CHUNK

STAGE1='c875754ec266e35233639bba7dd64165ca213f6f812e0d8e052ee39b2ecae6b0'


def bundle(receive=False,validation=False):
    path=Path('evidence/worker-stage1.z')
    if not path.is_file():
        path=Path('runs/worker-stage1.z')
    original=path.read_bytes()
    if digest(original)!=STAGE1:
        raise ValueError('initial worker bundle changed')
    if not receive and not validation:
        return original
    # 重新编译完全相同的 fast 文件作对照。两个收包变体使用同一份新源码。
    data=json.loads(zlib.decompress(original))
    data['planned-rounds.csv']=Path('validation-rounds.csv' if validation else 'receive-rounds.csv').read_text()
    data['worker.py']=Path('validation_worker.py' if validation else 'worker.py').read_text()
    data['hpcc_rx.cpp']=Path('hpcc_fast.cpp').read_text()
    data['receive_queue.cpp']=Path('receive_queue.cpp').read_text()
    return zlib.compress(encode(data),9)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    stages=p.add_mutually_exclusive_group()
    stages.add_argument('--receive',action='store_true')
    stages.add_argument('--validation',action='store_true')
    p.add_argument('hosts',type=int,nargs='*')
    a=p.parse_args()
    data=bundle(a.receive,a.validation)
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
