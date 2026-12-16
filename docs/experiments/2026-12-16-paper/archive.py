"""Reproducible raw shards, with a hash list. No SDE or optional packages required."""
import argparse
import gzip
import hashlib
import io
from pathlib import Path
import re
import tarfile

BASE=Path(__file__).resolve().parent
SHARDS=((1,120,'fanin'),(121,150,'fairness'),(151,270,'burst'),
        (271,390,'alltoall'),(391,510,'hotspot'),(511,630,'asymmetric'),(631,645,'crossing'))
MEMBER=re.compile(r'r(\d{3})-[1-9][0-9]*/(meta\.json|meter\.z|h[123]\.z|failure\.txt|ok\.json)')


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def valid(name,lo,hi):
    m=MEMBER.fullmatch(name)
    return m is not None and lo<=int(m[1])<=hi


def build(root,target):
    target.mkdir(exist_ok=True,parents=True)
    hashes=[]
    for lo,hi,scene in SHARDS:
        label='%03d-%03d-%s.tar.gz'%(lo,hi,scene)
        dest=target/label
        files=[]
        for i in range(lo,hi+1):
            folders=sorted(root.glob('r%03d-*'%i))
            if sum((f/'ok.json').is_file() for f in folders)!=1:
                raise ValueError('missing or duplicate result %d'%i)
            for folder in folders:
                files.extend(sorted(folder.iterdir()))
        with gzip.GzipFile(str(dest),'wb',compresslevel=3,mtime=0) as buf:
            with tarfile.open(mode='w',fileobj=buf,format=tarfile.USTAR_FORMAT) as tar:
                for p in files:
                    name=p.relative_to(root).as_posix()
                    if not valid(name,lo,hi) or p.is_symlink():
                        raise ValueError(name)
                    content=p.read_bytes()
                    info=tarfile.TarInfo(name)
                    info.size=len(content)
                    tar.addfile(info,io.BytesIO(content))
        hashes.append(sha(dest)+'  '+label)
        print(label,len(files),dest.stat().st_size)
    (target/'SHA256SUMS').write_text('\n'.join(hashes)+'\n')


def extract(src,dest):
    sums={line.split()[1]:line.split()[0] for line in (src/'SHA256SUMS').read_text().splitlines()}
    for lo,hi,scene in SHARDS:
        p=src/('%03d-%03d-%s.tar.gz'%(lo,hi,scene))
        if sha(p)!=sums[p.name]:
            raise ValueError('bad archive '+p.name)
        with tarfile.open(p,'r:gz') as tf:
            for entry in tf:
                if not (entry.isfile() and valid(entry.name,lo,hi) and 0<=entry.size<32*1024**2):
                    raise ValueError('unexpected file '+entry.name)
                f=dest/entry.name
                f.parent.mkdir(exist_ok=True,parents=True)
                if f.is_symlink() or f.parent.is_symlink():
                    raise ValueError(f)
                data=tf.extractfile(entry).read()
                if f.exists():
                    if f.read_bytes()!=data:
                        raise ValueError('refuse overwrite '+str(f))
                else:
                    f.open('xb').write(data)
        print('verified',p.name)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=('pack','unpack'))
    p.add_argument('--records',type=Path,default=BASE/'runs/session1/records')
    p.add_argument('--raw',type=Path,default=BASE/'raw')
    a=p.parse_args()
    if a.action=='pack':
        build(a.records,a.raw)
    else:
        extract(a.raw,a.records)
