"""Cross-check the recorded hardware, software, schedules, and original raw captures."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
import zlib

import audit
import deploy
from wire import pairs
from probe import decode

ROOT=Path(__file__).resolve().parent
E=ROOT/'evidence/hardware'
PROD='2f233a06fa5c608c42f1e356bee87b0dbac82ff2b5fb66133b40e6020c5545fa'
PILOT='b327b77fcb31fb8ec379d748457d0de40bbc4f0f85a567e40d339e10b736b311'

def read(p):
    return json.loads(p.read_bytes())

def check(ok,*why):
    if not ok: raise ValueError(why)

def verify_bundles(save):
    # Retain the actual compressed form. Different zlib versions can encode identical JSON differently.
    bundle=deploy.bundle()
    if save:
        check(sha256(bundle).hexdigest()==PROD,'worker hash')
        (E/'host-bundle.z').write_bytes(bundle)
    check(audit.sha(E/'host-bundle.z')==PROD and
          zlib.decompress((E/'host-bundle.z').read_bytes())==zlib.decompress(bundle),'host version')
    assert 'WAI=80.;' in (ROOT/'hpcc_630.cpp').read_text()
    check((E/'deploy80.log').read_text().count("'ready': True")==3,'incomplete deployment')
    check(PROD in (E/'deploy80.log').read_text(),'worker delivery')
    check(PILOT in (ROOT/'evidence/pilot/deploy').read_text(),'pilot provenance')
    expected={k:v for v,k in (s.split() for s in (E/'hashes').read_text().splitlines())}
    for file in ('switch.c','perf630.p4'):
        check(audit.sha(ROOT/file)==expected[file],file)
    check('0 errors' in (E/'compile.txt').read_text(),'compiler')
    rtt=read(E/'calibration.json')
    avg=[]
    for src,dst in pairs('first'):
        item=rtt['pairs'][str(src)+str(dst)]
        avg.append(float(re.search(r'= [0-9.]+/([0-9.]+)/',item['log']).group(1))*1000)
        check('41 received, 0% packet loss' in item['log'],'unloaded loss')
    import math
    check(math.ceil(max(avg)*1.1/10)*10==rtt['rtt_us'],'RTT')
    binaries=set()
    for p in E.glob('preflight-*.json'):
        for h,r in read(p).items():
            info=r['info']
            binaries.add(info['binary'])
            check(info['plan']==audit.sha(ROOT/'planned-rounds.csv') and
                  info['cross']==audit.sha(ROOT/'crossing.csv') and info['unit'].startswith('PASS '),'manifest')
            for other in {'1','2','3'}-{h}:
                check(r['to'+other]['out'].count('ttl=62')==2,'two passes')
    check(len(binaries)==1,'binary mismatch',binaries)
    pilot_bins={e['info']['binary'] for e in read(next((ROOT/'evidence/pilot').glob('preflight-*.json'))).values()}
    check(not pilot_bins&binaries,'pilot binary')
    return next(iter(binaries)),rtt['rtt_us']

def verify_wire(out):
    rows=[]
    for mode in ('first','second','both'):
        for i,j in pairs(mode):
            m=read(ROOT/('wire/%s-%d-%d.json'%(mode,i,j)))
            data=ROOT/('wire/%d-right.jsonl'%m['token'])
            prev=None
            for l in data.read_text().splitlines():
                frame=bytes.fromhex(json.loads(l)['rx'])
                check(len(frame)==1296 and int.from_bytes(frame[38:40],'big')==1262,'DATA length')
                slots=frame[76:96]
                x=decode(slots,j)
                row=dict(mode=mode,src=i,dst=j,seq=json.loads(l)['i'],ttl=frame[22],
                         path=x[0][0]&4095,int_bytes=len(slots)-2)
                for hop,(path,q,tx,ts,code) in enumerate(x):
                    base='hop%d_'%(hop+1)
                    row[base+'cells']=q
                    row[base+'code']=code
                    row[base+'tx']=tx
                    row[base+'ts_ns']=ts
                    row[base+'tx_step']=(tx-prev[hop][2])%(1<<27) if prev else ''
                rows.append(row)
                prev=x
    check(len(rows)==240,'incomplete capture')
    audit.write_csv(out/'wire.csv',rows)
    return len(rows)

def verify_run(folder,out,binary,rtt):
    stats=read(out/'audit.json')
    check(stats['complete'] and stats['rounds']==645 and stats['matched']==215,'formal audit')
    orders={int(row['order']):row for row in csv.DictReader((out/'rounds.csv').open())}
    check(all(int(r['rtt_us'])==rtt for r in orders.values()),'calibration drift')
    check(all((int(r['ecn_flows'])==int(r['flows']) if r['algorithm']=='dctcp'
               else not int(r['ecn_flows'])) for r in orders.values()),'ECN check')
    check(read(E/'before.json')==read(E/'precheck.json')==read(E/'after.json'),'restore')
    check('BASELINE_RESTORED' in (E/'window.log').read_text(),'restore log')
    ok={}
    for p in sorted(E.glob('formal*.log')):
        for line in p.read_text().splitlines():
            if line.startswith('OK r'):
                _,job,n,size,k=line.split()
                check(job not in ok,'duplicated log entry')
                ok[job]=(int(n),int(size),int(k))
    check(set(ok)=={r['job'] for r in orders.values()},'log / raw mismatch')
    first=min(float(r['epoch']) for r in orders.values())
    for r in orders.values():
        check(ok[r['job']]==tuple(int(r[k]) for k in ('flows','bytes','samples')),'log record',r['job'])
    pre=min(float(e['info']['time']) for p in E.glob('preflight-*.json') for e in read(p).values())
    check(first>pre,'timing before binary deployment')
    for p in folder.glob('r*/ok.json'):
        m=read(p.parent/'meta.json')
        check(float(m['epoch'])>pre,'pilot trace',p)
    return dict(binary=binary,base_rtt_us=rtt,host_bundle=PROD,
                paired_wire_checks=240,restore_verified=True,**stats)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--save-bundle',action='store_true')
    p.add_argument('--preflight',action='store_true')
    p.add_argument('--out',type=Path,default=ROOT/'analysis')
    p.add_argument('--records',type=Path,default=ROOT/'runs/session1/records')
    a=p.parse_args()
    a.out.mkdir(exist_ok=True,parents=True)
    binary,rtt=verify_bundles(a.save_bundle)
    print('Binary',binary,'RTT',rtt,'wire rows',verify_wire(a.out))
    if not a.preflight:
        checks=verify_run(a.records,a.out,binary,rtt)
        (a.out/'verification.json').write_text(json.dumps(checks,indent=2)+'\n')
        print(checks)
