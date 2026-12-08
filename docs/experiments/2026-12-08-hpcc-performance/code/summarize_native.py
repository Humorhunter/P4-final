#!/usr/bin/env python3
"""Audit original sender/receiver records and produce reproducible per-run metrics."""
import pathlib,csv,json,urllib.request,hashlib,gzip,base64,math,io
R=pathlib.Path(__file__).resolve().parent

def fetch(h,name):
 if h==1:return (R/name).read_bytes()
 with urllib.request.urlopen(f'http://192.168.{h}.2:18080/{name}',timeout=10) as r:return r.read()
def rows(h,name):return list(csv.DictReader(io.StringIO(fetch(h,name).decode())))
def obj(h,name):return json.loads(fetch(h,name))
def q(x,p):
 x=sorted(x);z=(len(x)-1)*p;i=int(z);return x[i]+(x[min(i+1,len(x)-1)]-x[i])*(z-i)
index=json.loads((R/'index.json').read_text());output={'runs':[],'fairness':[],'audit':[],'fair_series':{}}
for name in index['symmetric']+index['asymmetric']+index['pilot']+index['fairness']:
 plan=[]
 for line in (R/'plans'/(name+'.tsv')).read_text().splitlines():
  fid,src,dst,size,offset=line.split();plan.append({'id':int(fid),'src':int(src),'dst':int(dst),'bytes':int(size),'offset':float(offset)})
 allrows={h:rows(h,f'runs/{name}/h{h}-flows.csv') for h in [1,2,3]};meta={h:obj(h,f'runs/{name}/h{h}-meta.json') for h in [1,2,3]}
 send={int(r['id']):r for h,rr in allrows.items() for r in rr if int(r['src'])==h};receive={int(r['id']):r for h,rr in allrows.items() for r in rr if int(r['dst'])==h}
 assert len(send)==len(receive)==len(plan),(name,'counts')
 assert all(m['rc']==0 for m in meta.values()),name
 for f in plan:
  a,b=send[f['id']],receive[f['id']]
  assert a['status']==b['status']=='ok'
  for k in ['id','src','dst','bytes']:assert int(a[k])==int(b[k])==f[k],(name,k)
  assert math.isclose(float(a['offset']),f['offset'],rel_tol=1e-10,abs_tol=1e-10)
  assert int(a['acked'])==int(b['received'])==f['bytes']
 epoch=meta[1]['epoch'];start=min(meta[f['src']]['epoch']+float(send[f['id']]['started']) for f in plan);end=max(meta[f['src']]['epoch']+float(send[f['id']]['ended']) for f in plan)
 # Fixed long-background IDs are >=300 in the original 0-based manifest.
 samples=[float(send[f['id']]['fct_ms']) for f in plan if f['id']<=300]
 late=[float(r['launch_delay_ms']) for r in send.values()]
 report={'run':name+'-hpcc','name':name,'algorithm':'hpcc','flows':len(samples),'all_flows':len(plan),'bytes':sum(f['bytes'] for f in plan),'span_seconds':end-start,'goodput_mbps':sum(f['bytes'] for f in plan)*8/(end-start)/1e6,'fct_p50_ms':q(samples,.5),'fct_p95_ms':q(samples,.95),'fct_p99_ms':q(samples,.99),'late_p99_ms':q(late,.99),'late_max_ms':max(late),'retrans':sum(int(r['retransmissions']) for r in send.values()),'start_epoch':start,'end_epoch':end,'epoch':epoch,'int_samples':sum(int(r['int_samples']) for r in send.values()),'max_int_queue_cells':max(int(r['max_queue_cells']) for r in send.values()),'udp_rcvbuf_errors':sum(m['udp_delta']['RcvbufErrors'] for m in meta.values()),'udp_checksum_errors':sum(m['udp_delta']['InCsumErrors'] for m in meta.values())}
 if name in index['symmetric']+index['asymmetric']:
  scenario,dataset,seed=name.split('-');report.update(scenario=scenario,dataset=dataset,seed=int(seed));output['runs'].append(report)
 elif name.startswith('pilot'):output['pilot']=report
 else:
  series=rows(3,f'runs/{name}/h3-series.csv');byid={i:[r for r in series if int(r['id'])==i] for i in [1,2]}
  # 1--5 seconds on the receiver clock; both 1 GiB flows are verified active.
  rates=[];times={}
  for i,rr in byid.items():
   before=max((r for r in rr if float(r['time_s'])<=1),key=lambda r:float(r['time_s']));after=min((r for r in rr if float(r['time_s'])>=5),key=lambda r:float(r['time_s']));assert int(after['received_bytes'])<1073741824
   rates.append((int(after['received_bytes'])-int(before['received_bytes']))*8/(float(after['time_s'])-float(before['time_s']))/1e6);times[str(i)]=[float(before['time_s']),float(after['time_s'])]
  # Native rows share exactly the same sampling instant per receiver iteration.
  assert times['1']==times['2'];j=sum(rates)**2/(2*sum(x*x for x in rates))
  fair={'run':name,'algorithm':'hpcc','seed':int(name.split('-')[-1]),'rates_mbps':rates,'sum_goodput_mbps':sum(rates),'jain':j,'window_times':times,'retrans':report['retrans'],'udp_rcvbuf_errors':report['udp_rcvbuf_errors'],'epoch':epoch,'start_epoch':start,'end_epoch':end}
  output['fairness'].append(fair)
  thin=[];previous=-1
  for r in byid[1]:
   t=float(r['time_s']);binid=int(t*10)
   if binid!=previous:
    match=next(x for x in byid[2] if x['time_s']==r['time_s']);thin.append([t,int(r['received_bytes']),int(match['received_bytes'])]);previous=binid
  output['fair_series'][name]={'epoch':epoch,'samples':thin,'sampling':'first native receiver sample per 100ms bucket; raw is 10ms'}
 output['audit'].append({'name':name,'plan_sha256':hashlib.sha256((R/'plans'/(name+'.tsv')).read_bytes()).hexdigest(),'senders':len(send),'receivers':len(receive),'all_complete':True,'binary_sha256':meta[1]['binary_sha256'],'raw_sha256':{str(h):hashlib.sha256(fetch(h,f'runs/{name}/h{h}-flows.csv')).hexdigest() for h in [1,2,3]}})
for seed in [11,22,33,44,55]:
 for alg in ['cubic','dctcp']:
  name=f'fair-{alg}-{seed}';meta={h:obj(h,f'runs/{name}/h{h}-tcp.json') for h in [1,2,3]};assert all(x['rc']==0 and not x['errors'] for x in meta.values());epoch=meta[1]['epoch'];series=obj(3,f'runs/{name}/receiver-series.json')
  before=max((r for r in series if r['epoch']<=epoch+1),key=lambda r:r['epoch']);after=min((r for r in series if r['epoch']>=epoch+5),key=lambda r:r['epoch']);assert all(after[str(i)]<1073741824 for i in [1,2]);rates=[(after[str(i)]-before[str(i)])*8/(after['epoch']-before['epoch'])/1e6 for i in [1,2]]
  infos=[meta[h]['rows'][0] for h in [1,2]]
  output['fairness'].append({'run':name,'algorithm':alg,'seed':seed,'rates_mbps':rates,'sum_goodput_mbps':sum(rates),'jain':sum(rates)**2/(2*sum(x*x for x in rates)),'window_times':{str(i):[before['epoch']-epoch,after['epoch']-epoch] for i in [1,2]},'retrans':sum(r['retransmissions'] for r in infos),'epoch':epoch,'start_epoch':min(r['start_epoch'] for r in infos),'end_epoch':max(r['end_epoch'] for r in infos),'tcp_info':infos})
  thin=[];previous=-1
  for r in series:
   t=r['epoch']-epoch;binid=int(t*10)
   if binid!=previous:thin.append([t,r['1'],r['2']]);previous=binid
  output['fair_series'][name]={'epoch':epoch,'samples':thin,'sampling':'first receiver sample per 100ms bucket; raw is 20ms'}
raw=json.dumps(output,separators=(',',':')).encode();compressed=gzip.compress(raw,compresslevel=9);(R/'performance-summary.json').write_bytes(raw);(R/'performance-summary.json.gz').write_bytes(compressed);(R/'performance-summary.b64').write_bytes(base64.b64encode(compressed));print('SUMMARY',len(compressed),len(base64.b64encode(compressed)),hashlib.sha256(compressed).hexdigest())
print('AUDIT_OK',len(output['runs']),len(output['fairness']),len(output['audit']))
