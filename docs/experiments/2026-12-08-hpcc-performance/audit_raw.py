#!/usr/bin/env python3
"""Offline audit of original endpoint records; no network or hardware access."""
from pathlib import Path
import json,lzma,tarfile,hashlib,math,csv,io,struct
R=Path(__file__).resolve().parent
raw=(R/'raw/all-flow-raw.json.xz').read_bytes()
assert hashlib.sha256(raw).hexdigest()=='957f90029b8385e9ba298cf9455f1b925bf799646760e5dffbfe3d3c997f7b20'
d=json.loads(lzma.decompress(raw));summary=json.loads((R/'raw/performance-summary.json').read_text())
def close(a,b):assert math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-8),(a,b)
def quantile(v,p):
 v=sorted(v);z=(len(v)-1)*p;i=int(z);return v[i]+(v[min(i+1,len(v)-1)]-v[i])*(z-i)
metrics={x['name']:x for x in summary['runs']};metrics[summary['pilot']['name']]=summary['pilot']
fair={x['run']:x for x in summary['fairness']}
with tarfile.open(R/'code/native-inputs.tgz') as tar:
 for audit in summary['audit']:
  n=audit['name'];records={h:d[h]['runs'][n] for h in ['1','2','3']}
  if n.startswith('fair-'):
   plans=[{'id':i,'src':i,'dst':3,'bytes':1073741824,'offset':0} for i in [1,2]]
  else:
   b=tar.extractfile('plans/'+n+'.tsv').read();assert hashlib.sha256(b).hexdigest()==audit['plan_sha256'];plans=[]
   for line in b.decode().splitlines():
    i,s,t,size,offset=line.split();plans.append(dict(id=int(i),src=int(s),dst=int(t),bytes=int(size),offset=float(offset)))
  send={int(r['id']):r for h,v in records.items() for r in v['flows'] if r['src']==h};recv={int(r['id']):r for h,v in records.items() for r in v['flows'] if r['dst']==h}
  assert len(send)==len(recv)==len(plans)==audit['senders']==audit['receivers']
  for h,v in records.items():
   assert v['meta']['rc']==0 and v['meta']['binary_sha256']==audit['binary_sha256']
   # Recover the original CSV bytes, including CR/LF convention, and verify hash.
   rows=v['flows'];matches=[]
   for eol in ['\n','\r\n']:
    out=io.StringIO();w=csv.DictWriter(out,fieldnames=list(rows[0]),lineterminator=eol);w.writeheader();w.writerows(rows);matches.append(hashlib.sha256(out.getvalue().encode()).hexdigest())
   assert audit['raw_sha256'][h] in matches,(n,h,'raw csv hash')
  for p in plans:
   a,b=send[p['id']],recv[p['id']];assert a['status']==b['status']=='ok'
   for k in ['id','src','dst','bytes']:assert int(a[k])==int(b[k])==p[k]
   if not n.startswith('fair-'):close(float(a['offset']),p['offset'])
   assert int(a['acked'])==int(b['received'])==p['bytes']
  retrans=sum(int(x['retransmissions']) for x in send.values())
  if n in metrics:
   m=metrics[n];assert retrans==m['retrans'];v=[float(r['fct_ms']) for i,r in send.items() if i<=300]
   for q in [50,95,99]:close(quantile(v,q/100),m[f'fct_p{q}_ms'])
   start=min(records[str(p['src'])]['meta']['epoch']+float(send[p['id']]['started']) for p in plans);end=max(records[str(p['src'])]['meta']['epoch']+float(send[p['id']]['ended']) for p in plans)
   close(start,m['start_epoch']);close(end,m['end_epoch']);close(sum(p['bytes'] for p in plans)*8/(end-start)/1e6,m['goodput_mbps'])
   for field,counter in [('udp_rcvbuf_errors','RcvbufErrors'),('udp_checksum_errors','InCsumErrors')]:assert sum(r['meta']['udp_delta'][counter] for r in records.values())==m[field]
  else:
   f=fair[n];assert retrans==f['retrans'];rates=[]
   for i in [1,2]:
    rr=[r for r in records['3']['series'] if int(r['id'])==i];a=max((r for r in rr if float(r['time_s'])<=1),key=lambda x:float(x['time_s']));b=min((r for r in rr if float(r['time_s'])>=5),key=lambda x:float(x['time_s']));assert int(b['received_bytes'])<1073741824;rates.append((int(b['received_bytes'])-int(a['received_bytes']))*8/(float(b['time_s'])-float(a['time_s']))/1e6)
   for a,b in zip(rates,f['rates_mbps']):close(a,b)
   close(sum(rates)**2/(2*sum(x*x for x in rates)),f['jain'])
for n,f in fair.items():
 if f['algorithm']=='hpcc':continue
 rec={h:d[h]['runs'][n] for h in ['1','2','3']};assert all(r['tcp']['rc']==0 and not r['tcp']['errors'] for r in rec.values());epoch=rec['3']['tcp']['epoch'];series=rec['3']['series'];a=max((x for x in series if x['epoch']<=epoch+1),key=lambda x:x['epoch']);b=min((x for x in series if x['epoch']>=epoch+5),key=lambda x:x['epoch']);rates=[(b[str(i)]-a[str(i)])*8/(b['epoch']-a['epoch'])/1e6 for i in [1,2]]
 for v,w in zip(rates,f['rates_mbps']):close(v,w)
 close(sum(rates),f['sum_goodput_mbps']);close(sum(rates)**2/(2*sum(x*x for x in rates)),f['jain'])
 assert sum(rec[h]['tcp']['rows'][0]['retransmissions'] for h in ['1','2'])==f['retrans']
 if f['algorithm']=='dctcp':
  for h in ['1','2']:assert struct.unpack_from('H',bytes.fromhex(rec[h]['tcp']['rows'][0]['tcp_cc_info_hex']))[0]==1
print('AUDIT_OK: 106 native sender/receiver runs, 100 matrix metrics, 15 fairness runs; raw CSV hashes match')
