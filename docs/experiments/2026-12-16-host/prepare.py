"""Bind read-only inputs from the archived two-pass campaign and create the A/B schedule."""
import csv
import hashlib
import io
from pathlib import Path
import os
import subprocess
import sys

HERE=Path(__file__).resolve().parent
PREV=HERE.parent/('p4-101-twohop-630-2026-12-15' if HERE.name.startswith('p4-101-host')
                  else '2026-12-15-twohop-630')
BASE='38855f77ddd65f23fc3d59636e6d2e97cb912849'
SUMS='3d4889e2b711c2cfb092cfce99471858210b07eeea0ac0c04e5b8dca0f65771f'
FILES=['campaign.py','link.py','control.py','window.py','switch.c','perf630.p4',
       'tcp_replay.py','hpcc_630.cpp','bootstrap.py','build.sh']


def pinned(name,sha):
    # 演示版也会更新上个目录，只有通过原归档摘要的文件才能组成对照。
    path=PREV/name
    data=path.read_bytes() if path.is_file() else b''
    if hashlib.sha256(data).hexdigest()!=sha:
        repo=Path(os.getenv('P630_REPO',str(HERE.parents[2])))
        data=subprocess.check_output(['git','--git-dir='+str(repo/'.git'),'--work-tree='+str(repo),
                                      'show',BASE+':docs/experiments/2026-12-15-twohop-630/'+name])
    if hashlib.sha256(data).hexdigest()!=sha:
        raise ValueError('baseline digest mismatch: '+name)
    return data


def schedule(data):
    rows=list(csv.DictReader(io.StringIO(data.decode())))
    assert len(rows)==630
    # 同一组内轮换先后顺序。保留原始行号与输入哈希，只替换比较的端点实现。
    for row in rows:
        base=row['algorithm']
        row['variant']=dict(cubic='legacy',dctcp='dctcp',hpcc='fast')[base]
        if base=='cubic':
            row['algorithm']='hpcc'
        row['phase']='host-ab'
    for j in range(0,len(rows),3):
        triple=rows[j:j+3]
        assert len({(r['scenario'],r['dataset'],r['seed_or_repeat'],r['bottleneck_hop'],
                     r['sha256']) for r in triple})==1
        assert {r['variant'] for r in triple}=={'fast','legacy','dctcp'}
    buf=io.StringIO()
    out=csv.DictWriter(buf,fieldnames=list(rows[0]),lineterminator='\n')
    out.writeheader()
    out.writerows(rows)
    data=buf.getvalue().encode()
    p=HERE/'planned-rounds.csv'
    if not p.exists():
        p.open('xb').write(data)
    assert p.read_bytes()==data
    print('matched',len(rows)//3,'triples',hashlib.sha256(data).hexdigest())
    for row in rows:
        row['algorithm']='hpcc'
        row['phase']='receive'
        row['variant']={'fast':'fast','legacy':'spin','dctcp':'queue'}[row['variant']]
    buf=io.StringIO()
    out=csv.DictWriter(buf,fieldnames=list(rows[0]),lineterminator='\n')
    out.writeheader()
    out.writerows(rows)
    data=buf.getvalue().encode()
    p=HERE/'receive-rounds.csv'
    if not p.exists():
        p.open('xb').write(data)
    assert p.read_bytes()==data
    print('receive',len(rows)//3,'triples',hashlib.sha256(data).hexdigest())
    for row in rows:
        row['phase']='validation'
        row['variant']={'fast':'queue','spin':'legacy','queue':'dctcp'}[row['variant']]
        row['algorithm']='dctcp' if row['variant']=='dctcp' else 'hpcc'
    buf=io.StringIO()
    out=csv.DictWriter(buf,fieldnames=list(rows[0]),lineterminator='\n')
    out.writeheader()
    out.writerows(rows)
    data=buf.getvalue().encode()
    p=HERE/'validation-rounds.csv'
    if not p.exists():
        p.open('xb').write(data)
    assert p.read_bytes()==data
    print('validation',len(rows)//3,'triples',hashlib.sha256(data).hexdigest())


def prepare():
    sums={name:sha for sha,name in (s.split('  ',1) for s in pinned('SHA256SUMS',SUMS).decode().splitlines())}
    deps={name:pinned(name,sums[name]) for name in FILES+['planned-rounds.csv','audit.py']}
    schedule(deps['planned-rounds.csv'])
    if '--switch' not in sys.argv:
        return
    for name in FILES:
        path=HERE/name
        if not path.exists():
            path.open('xb').write(deps[name])
        assert path.read_bytes()==deps[name],name
    for name in ['plans','.build']:
        path=HERE/name
        if not path.exists() and (PREV/name).exists():
            path.symlink_to(PREV/name,target_is_directory=True)
    (HERE/'runs').mkdir(exist_ok=True)
    print('ready',HERE)


if __name__=='__main__':
    prepare()
