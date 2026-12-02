#!/usr/bin/env python3
"""将原始结果压缩归档，并生成便于核验的逐流 CSV；不改动原始记录。"""
import json,csv,struct,hashlib,tarfile,base64,sys
from pathlib import Path
root=Path('.')
files=list(root.glob('*-sender/flows.json'))
if files:
 with open('flow-metrics.csv','w') as out:
  fields=['run','id','bytes','status','fct_ms','lateness_ms','launch_epoch','total_retrans','ecn_negotiated','dctcp_enabled','dctcp_alpha','delivered_ce']
  writer=csv.DictWriter(out,fieldnames=fields);writer.writeheader()
  for path in sorted(files):
   for r in json.loads(path.read_text()):
    t=bytes.fromhex(r.get('tcp_info_hex','')); cc=bytes.fromhex(r.get('tcp_cc_info_hex',''))
    row={k:r.get(k,'') for k in fields};row['run']=path.parent.name.removesuffix('-sender') if hasattr(str,'removesuffix') else path.parent.name[:-7]
    row.update(total_retrans=struct.unpack_from('<I',t,100)[0] if len(t)>=104 else '',ecn_negotiated=int(bool(t[5]&8)) if len(t)>5 else '',dctcp_enabled=struct.unpack_from('<H',cc)[0] if r['algorithm']=='dctcp' and len(cc)>=16 else '',dctcp_alpha=struct.unpack_from('<I',cc,4)[0] if r['algorithm']=='dctcp' and len(cc)>=16 else '',delivered_ce=struct.unpack_from('<I',t,196)[0] if len(t)>=200 else '')
    writer.writerow(row)
 records=[]
 for p in sorted(files):
  r=json.loads(p.read_text());records.append({'run':p.parent.name,'flows':len(r),'ok':sum(x['status']=='ok' for x in r),'bytes':sum(x.get('acknowledged_bytes',0) for x in r),'pairs_sha256':hashlib.sha256(json.dumps(sorted((x['id'],x['bytes']) for x in r)).encode()).hexdigest()})
else:
 records=[]
 for p in sorted(root.glob('*-receiver/received.jsonl')):
  r=[json.loads(x) for x in p.read_text().splitlines()];records.append({'run':p.parent.name,'flows':len(r),'ok':sum(x['status']=='ok' for x in r),'bytes':sum(x.get('received_bytes',0) for x in r),'pairs_sha256':hashlib.sha256(json.dumps(sorted((x['id'],x.get('received_bytes',0)) for x in r)).encode()).hexdigest()})
Path('integrity-summary.json').write_text(json.dumps(records,indent=2))
with tarfile.open('host-results.tgz','w:gz') as tar:
 for path in sorted(root.rglob('*')):
  if path.is_file() and (path.suffix in ['.json','.jsonl','.log','.txt','.csv'] or path.name in ['cdf_tcp.py','cdf_campaign.py','cdf_summarize.py']):tar.add(path,arcname=str(path))
b=Path('host-results.tgz').read_bytes();Path('host-results.b64').write_bytes(base64.b64encode(b));print(json.dumps({'archive_bytes':len(b),'base64_bytes':len(base64.b64encode(b)),'sha256':hashlib.sha256(b).hexdigest()}))
for r in records:print(r['run'],r['ok'],'/',r['flows'],'bytes',r['bytes'])
