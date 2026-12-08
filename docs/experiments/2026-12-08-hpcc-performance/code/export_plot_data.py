import pathlib,json,csv,gzip,base64,hashlib,sys
root=pathlib.Path(__file__).resolve().parent;h=int(sys.argv[1]);out={'host':h,'runs':{}}
for d in sorted((root/'runs').iterdir()):
 if not d.is_dir():continue
 r={}
 for kind in ['flows','meta','tcp']:
  p=d/(f'h{h}-'+kind+('.csv' if kind=='flows' else '.json'))
  if p.exists():r[kind]=list(csv.DictReader(p.open())) if kind=='flows' else json.loads(p.read_text())
 if d.name.startswith('fair-hpcc') and h==3:
  p=d/'h3-series.csv';r['series']=list(csv.DictReader(p.open()))
 if d.name.startswith('fair-') and (d/'receiver-series.json').exists():r['series']=json.loads((d/'receiver-series.json').read_text())
 out['runs'][d.name]=r
raw=json.dumps(out,separators=(',',':')).encode();z=gzip.compress(raw,compresslevel=9);p=root/f'plot-h{h}.json.gz';p.write_bytes(z);(root/f'plot-h{h}.b64').write_bytes(base64.b64encode(z));print(len(z),len(base64.b64encode(z)),hashlib.sha256(z).hexdigest())
