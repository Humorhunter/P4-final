#!/usr/bin/env python3
"""校验每个 Host 的收发完整性，保留逐流紧凑指标与原始文件哈希。"""
import json,gzip,base64,hashlib,struct,argparse,statistics
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--host',required=True);a=p.parse_args()
runs=json.loads(Path('plans/schedule.json').read_text());report={'host':a.host,'runs':[],'errors':[],'hashes':{}}
def filehash(path):
 b=path.read_bytes();report['hashes'][str(path)]=hashlib.sha256(b).hexdigest();return b
received={}
for alg in ['cubic','dctcp']:
 path=Path(alg+'-receiver/received.jsonl')
 rows=[json.loads(x) for x in filehash(path).decode().splitlines()]
 for r in rows:
  if r['status']!='ok':report['errors'].append({'receiver':r});continue
  key=(alg,r['id'])
  if key in received:report['errors'].append({'duplicate':key})
  received[key]=r
for r in runs:
 plan=json.loads(filehash(Path('plans')/r['plan']));expected={f['id']+1000000*(r['index']+1):f for f in plan['flows'] if f['src']==a.host}
 path=Path(r['name']+'-sender/flows.json')
 if not path.exists():report['errors'].append({'missing_sender':r['name']});continue
 rows=json.loads(filehash(path));got={x['id']:x for x in rows}
 if len(got)!=len(rows) or set(expected)!=set(got):report['errors'].append({'sender_ids':r['name']})
 compact=[]
 for fid,f in expected.items():
  x=got.get(fid,{})
  if x.get('status')!='ok' or x.get('acknowledged_bytes')!=f['bytes'] or x.get('actual_algorithm')!=r['algorithm']:report['errors'].append({'sender_mismatch':[r['name'],fid,x]});continue
  t=bytes.fromhex(x['tcp_info_hex']);cc=bytes.fromhex(x.get('tcp_cc_info_hex',''))
  tcp_ecn=bool(t[5]&8);enabled=struct.unpack_from('<H',cc)[0] if r['algorithm']=='dctcp' and len(cc)>=16 else 0
  if r['algorithm']=='dctcp' and not(tcp_ecn and enabled):report['errors'].append({'dctcp_not_enabled':[r['name'],fid]})
  compact.append([fid,round(x['fct_ms'],6),round(x['lateness_ms'],6),round(x['launch_epoch'],6),struct.unpack_from('<I',t,100)[0],int(tcp_ecn),enabled,struct.unpack_from('<I',t,196)[0] if len(t)>=200 else 0,struct.unpack_from('<I',cc,4)[0] if len(cc)>=16 and r['algorithm']=='dctcp' else 0])
 dest=[f for f in plan['flows'] if f['dst']==a.host];ok=0
 for f in dest:
  x=received.get((r['algorithm'],f['id']+1000000*(r['index']+1)))
  if not x or x.get('received_bytes')!=f['bytes'] or x.get('algorithm')!=r['algorithm'] or x.get('peer',[None])[0]!={'h1':'192.168.1.2','h2':'192.168.2.2','h3':'192.168.3.2'}[f['src']]:report['errors'].append({'receiver_mismatch':[r['name'],f['id'],x]})
  else:ok+=1
 report['runs'].append({'name':r['name'],'sent':len(rows),'received':ok,'expected_received':len(dest),'metrics':compact})
expected_receives={(r['algorithm'],f['id']+1000000*(r['index']+1)) for r in runs for f in json.loads((Path('plans')/r['plan']).read_text())['flows'] if f['dst']==a.host}
if set(received)!=expected_receives:report['errors'].append({'receiver_id_set_mismatch':True})
report['environment']=Path('environment.txt').read_text()
report['starts']={str(p):json.loads(p.read_text()) for p in Path('.').glob('start-*.json')}
report['fields']=['global_id','fct_ms','lateness_ms','launch_epoch','retrans','ecn','dctcp_enabled','delivered_ce','alpha']
for pattern in ['*-client.log','*start*.json','*.py']:
 for path in Path('.').glob(pattern):filehash(path)
raw=json.dumps(report,separators=(',',':')).encode();Path('verified-results.json').write_bytes(raw)
b=gzip.compress(raw,mtime=0);Path('verified-results.json.gz').write_bytes(b);Path('verified-results.b64').write_bytes(base64.b64encode(b))
print(json.dumps({'host':a.host,'runs':len(report['runs']),'sent':sum(r['sent'] for r in report['runs']),'received':sum(r['received'] for r in report['runs']),'errors':len(report['errors']),'base64_bytes':len(base64.b64encode(b)),'sha256':hashlib.sha256(b).hexdigest()}))
if report['errors']:print(json.dumps(report['errors'][:5]))
