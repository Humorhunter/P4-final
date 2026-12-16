"""Hardware recovery check, separate from all timed runs."""
import argparse
import csv
import io
import json
from pathlib import Path
import time
import zlib
import campaign
from campaign import preflight, HOSTS
from link import Link, encode, digest


def main(output,receive,validation):
    if receive or validation:
        from receive_stage import select
        select(validation)
    link=Link()
    output.mkdir()
    preflight(link,output/'preflight.json')
    meta=json.loads((output/'preflight.json').read_bytes())
    assert len({v['info']['queue' if validation else 'fast'] for v in meta.values()})==1
    expected={}
    for line in Path('check.tsv').read_text().splitlines():
        fid,src,dst,n,_=line.split()
        expected[fid]=int(src),int(dst),int(n)
    for n in ((1,2,3) if receive else (1,3)):
        variant=campaign.ROWS[n]['variant']
        job='check-'+variant+'-'+str(int(time.time()))
        path=output/job
        path.mkdir()
        sync={i:link.sync(i) for i in HOSTS}
        assert max(v[0] for v in sync.values())<.010
        start=time.time()+.50
        for i in HOSTS:
            link.json(i,'start',job,n,start+sync[i][1])
        sent,got={},{}
        retries=0
        for i in HOSTS:
            while True:
                assert time.time()<start+50
                st=link.json(i,'status',job)
                if st['done']:
                    break
                time.sleep(.12)
            b=link.fetch(i,job,st)
            (path/('h%d.z'%i)).write_bytes(b)
            raw=json.loads(zlib.decompress(b))
            m=raw['meta']
            print(variant,i,raw['files']['run.log'].strip(),flush=True)
            assert m['sha256']==digest(Path('check.tsv').read_bytes()) and m['variant']==variant
            assert m['rc']==0 and m['command'][-2:]==['1009','113']
            for r in csv.DictReader(io.StringIO(raw['files']['hp-flows.csv'])):
                k=r['id']
                a,d,size=expected[k]
                assert r['status']=='ok' and int(r['bytes'])==size
                if i==a:
                    sent[k]=int(r['acked'])
                    retries+=int(r['retransmissions'])
                    assert int(r['int_samples'])>0
                else:
                    assert i==d
                    got[k]=int(r['received'])
                    assert int(r['rx_packets'])-int(r['duplicates'])==(size+1199)//1200
        assert sent==got=={k:v[2] for k,v in expected.items()} and retries>=9
        result=dict(job=job,delivered=sum(sent.values()),flows=len(sent),retransmissions=retries)
        (path/'ok.json').write_bytes(encode(result))
        print('RECOVERED',result,flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('output',type=Path)
    stages=p.add_mutually_exclusive_group()
    stages.add_argument('--receive',action='store_true')
    stages.add_argument('--validation',action='store_true')
    a=p.parse_args()
    main(a.output,a.receive,a.validation)
