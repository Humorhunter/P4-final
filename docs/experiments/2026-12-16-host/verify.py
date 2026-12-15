"""Verify archived source, host preflights, receipt summaries, failures and restoration."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import zlib
from prepare import HERE
from analyze import schedule
from audit import check, sha

BUNDLES=['c875754ec266e35233639bba7dd64165ca213f6f812e0d8e052ee39b2ecae6b0','017a79543b8c6e488d051254f15a8bada0ca81fcfcde1205dbaeacf5b23c7a98','ba76aa3114086923c1963801f45ffe59a2ecdfd8b5ac55449b9fd48e71f498ad']


def read(p):
    return json.loads(p.read_bytes())


def hosts(preflight,variants,digest):
    seen=set()
    metadata=read(preflight)
    check(set(metadata)=={'1','2','3'},'workers')
    for h,data in metadata.items():
        check(data['info']['plan']==digest and data['info']['host']==int(h),'preflight plan',h)
        seen.add(tuple(data['info'][x] for x in variants))
        for dst in set(metadata)-{h}:
            ping=data['to'+dst]
            check(ping['rc']==0 and ping['out'].count('ttl=62')==2,'double pass',h,dst)
    check(len(seen)==1,'host binary hashes')
    return seen.pop()


def check_stage(stage,ev):
    tag=['','-rx','-validation'][stage-1]
    sub=ev/('session'+(tag or '1'))
    arch=ev/f'worker-stage{stage}.z'
    check(sha(arch)==BUNDLES[stage-1],'deploy package',arch)
    contents=json.loads(zlib.decompress(arch.read_bytes()))
    plan=HERE/(['planned','receive','validation'][stage-1]+'-rounds.csv')
    check(contents['planned-rounds.csv']==plan.read_text(),'distributed schedule')
    check(contents['check.tsv']==(HERE/'check.tsv').read_text(),'smoke')
    rows=schedule(stage==2,stage==3)
    for row in rows.values():
        original=contents['plans/'+Path(row['source']).name]
        check(hashlib.sha256(original.encode()).hexdigest()==row['sha256'],'distributed input')
    builds=[('fast','binary'),('fast','spin','queue'),('queue','legacy')][stage-1]
    tests=sorted(sub.glob('preflight-*.json'))
    tests.append(ev/('smoke'+tag)/'preflight.json')
    binaries={hosts(p,builds,sha(plan)) for p in tests}
    check(len(tests)>1 and len(binaries)==1,'builds during campaign',tests)
    data=HERE/('analysis'+tag)
    with (data/'rounds.csv').open() as src:
        measured=list(csv.DictReader(src))
    check(len(measured)==630 and set(map(int,[r['order'] for r in measured]))==set(rows),'orders')
    for m in measured:
        r=rows[int(m['order'])]
        check(all(m[k]==r[k] for k in ('variant','sha256','scenario','dataset','seed_or_repeat',
                                        'bottleneck_hop','algorithm')),'row binding')
        check(not int(m['udp_checksum']),'udp checksum error',m['job'])
    audit=read(data/'audit.json')
    check(audit['complete'] and audit['triples']==210,'audit')
    total=0
    for p in (HERE/('raw'+tag)/'SHA256SUMS').read_text().splitlines():
        want,file=p.split('  ')
        check(sha(HERE/('raw'+tag)/file)==want,file)
        total+=1
    check(total==6,'raw archives')
    if stage in (2,3):
        worker='validation_worker.py' if stage==3 else 'worker.py'
        for local,src in [(worker,'worker.py'),('receive_queue.cpp','receive_queue.cpp'),
                          ('hpcc_fast.cpp','hpcc_rx.cpp')]:
            check((HERE/local).read_text()==contents[src],local)
    return dict(zip(builds,binaries.pop())),contents


def verify(ev):
    a,u=check_stage(1,ev)
    b,v=check_stage(2,ev)
    c,w=check_stage(3,ev)
    check(a['fast']==b['fast'] and b['queue']==c['queue'] and a['binary']==c['legacy'],'binary drift')
    for name in ['hpcc_fast.cpp','hpcc_630.cpp','tcp_replay.py','link.py']:
        check(u[name]==v[name]==w[name],name)
    for name in ['hpcc_rx.cpp','receive_queue.cpp']:
        check(v[name]==w[name],name)
    before=ev/'session1/before.json'
    after=ev/'session1/after.json'
    check(read(before)==read(after),'restored baseline')
    check('BASELINE_RESTORED' in (ev/'session1-window.log').read_text(),'window incomplete')
    print('verified: three stages, paired inputs, shared controls, archives and restoration')
    print('queue',c['queue'])


def seal():
    lines=[]
    for f in sorted(HERE.rglob('*')):
        rel=f.relative_to(HERE)
        if rel.parts[0] in ('runs','inbox','__pycache__','.build','plans') or f.is_symlink():
            continue
        if f.is_file() and str(rel)!='SHA256SUMS':
            lines.append(sha(f)+'  '+str(rel))
    (HERE/'SHA256SUMS').write_text('\n'.join(lines)+'\n')
    print('sha256 files',len(lines))


if __name__=='__main__':
    arg=argparse.ArgumentParser()
    arg.add_argument('--seal',action='store_true',help='Regenerate SHA256SUMS in a clean export')
    a=arg.parse_args()
    verify(HERE/'evidence')
    if a.seal:
        seal()
