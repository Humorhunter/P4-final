"""Check local evidence links and enumerate the publishable files for this experiment."""
from hashlib import sha256
from pathlib import Path
import argparse
import re

root=Path(__file__).resolve().parent
manifest=root/'SHA256SUMS'
folders={'analysis','evidence','figures','plans','raw','wire'}
docs={'README.md','HANDOFF.md','METHODS.md','REPRODUCE.md'}

def main(write):
    paths=[]
    for p in sorted(root.iterdir()):
        if p.name in {'runs','__pycache__','.build','inbox','.DS_Store','SHA256SUMS'}:
            continue
        if p.name in folders:
            paths.extend(sorted(f for f in p.rglob('*') if f.is_file() and f.name!='.DS_Store'))
        elif p.name=='.gitignore' or p.suffix in {'.md','.sh','.py','.cpp','.c','.p4','.csv'}:
            paths.append(p)
        else:
            raise ValueError(('unexpected item',p))
    rel={f.relative_to(root).as_posix() for f in paths}
    if docs-rel:
        raise ValueError(('missing report files',docs-rel))
    for d in docs:
        for link in re.findall(r'\]\(([^)]+)\)',(root/d).read_text()):
            if link.startswith(('https://','#')):continue
            local=link.split('#')[0]
            if not (local in rel or local=='SHA256SUMS' or
                    (local.endswith('/') and any(r.startswith(local) for r in rel))):
                raise ValueError(('unpublished link',d,link))
    checks=[]
    for f in paths:
        if f.is_symlink() or f.resolve()!=f or f.stat().st_size>=50*1024**2:
            raise ValueError(f)
        checks.append(sha256(f.read_bytes()).hexdigest()+'  '+f.relative_to(root).as_posix()+'\n')
    data=''.join(checks)
    if write:
        manifest.write_text(data)
    elif data!=manifest.read_text():
        raise ValueError('file list or checksum differs')
    print(len(paths),'files,',sum(p.stat().st_size for p in paths),'bytes, local report links OK')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--write',action='store_true')
    main(p.parse_args().write)
