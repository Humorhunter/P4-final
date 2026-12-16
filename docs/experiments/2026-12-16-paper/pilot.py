"""Keep the earlier 31 checks reproducible without mixing them into the main results."""
from pathlib import Path
import argparse
import json
import zlib
import archive
from audit import BASE,check
from link import encode,digest
from deploy import bundle
from verify import PILOT

def run(pack):
    e=BASE/'evidence/pilot'
    archive.SHARDS=((1,31,'pilot'),)
    if pack:
        # Reverse the one source edit between the two uploads, and require a byte-for-byte match.
        files=json.loads(zlib.decompress(bundle()))
        files['hpcc_630.cpp']=''.join(x for x in files['hpcc_630.cpp'].splitlines(keepends=True)
            if not x.startswith('// 论文实验参数')).replace('WAI=80.;','WAI=1200.;')
        raw=zlib.compress(encode(files),9)
        check(digest(raw)==PILOT,'pilot bundle hash')
        (e/'host-bundle.z').write_bytes(raw)
        archive.build(BASE/'runs/pilot',e/'raw')
    check(digest((e/'host-bundle.z').read_bytes())==PILOT,'wrong pilot')
    archive.extract(e/'raw',BASE/'runs/pilot-check')
    print('Pilot has a separate archive and is excluded from all formal tables.')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--pack',action='store_true')
    run(p.parse_args().pack)
