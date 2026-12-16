import tarfile,pathlib,hashlib,json
root=pathlib.Path(__file__).resolve().parent
h=int(__import__('sys').argv[1]);name=f'complete-h{h}.tar.gz'
with tarfile.open(root/name,'w:gz') as t:
 t.add(root/f'native-h{h}.tar.xz',arcname=f'native-h{h}.tar.xz')
 for p in (root/'runs').glob('fair-*'):
  if not p.name.startswith('fair-hpcc-'):t.add(p,arcname=str(p.relative_to(root)))
 for p in root.glob('*.log'):t.add(p,arcname=p.name)
 for p in root.glob('*.py'):t.add(p,arcname=p.name)
 for p in ['index.json','hpcc_native.cpp']:t.add(root/p,arcname=p)
raw=(root/name).read_bytes();print('EVIDENCE',name,len(raw),hashlib.sha256(raw).hexdigest())
