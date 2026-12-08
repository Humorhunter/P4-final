#!/usr/bin/env python3
"""Reproduce the complete matched HPCC / CUBIC / DCTCP comparison."""
from pathlib import Path
import json,gzip,hashlib,tarfile,struct
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
ROOT=Path(__file__).resolve().parent; RAW=ROOT/'raw'; OUT=ROOT/'figures';OUT.mkdir(exist_ok=True)
summary=json.loads((RAW/'performance-summary.json').read_text())
old=pd.read_csv(RAW/'historical/runs.csv.gz'); oldflows=pd.read_csv(RAW/'historical/flows.csv.gz')
hp=pd.DataFrame(summary['runs']);runs=pd.concat([old,hp],ignore_index=True)
KEY=['scenario','dataset','seed'];SCENARIOS=['fanin','alltoall','hotspot','burst','asymmetric'];DATASETS=['WebSearch','FbHdp','AliStorage2019','GoogleRPC2008'];ALGS=['cubic','dctcp','hpcc'];COLORS=dict(zip(ALGS,['#4076ac','#d17b26','#168675']))
plt.rcParams.update({'font.size':10,'axes.spines.top':False,'axes.spines.right':False,'savefig.dpi':170})
assert len(hp)==100 and len(runs)==300 and not runs.duplicated(KEY+['algorithm']).any()
# Reconstruct TSV byte-for-byte from the historical CSV manifest. This checks
# endpoints, sizes and precise offsets, beyond merely matching seed labels.
audit={r['name']:r for r in summary['audit']};checks=[]
for key,g in oldflows.groupby(KEY):
 a=g[g.algorithm=='cubic'].sort_values('id'); b=g[g.algorithm=='dctcp'].sort_values('id')
 cols=['id','src','dst','bytes','offset','phase','kind'];assert a[cols].reset_index(drop=True).equals(b[cols].reset_index(drop=True))
 name=f'{key[0]}-{key[1]}-{key[2]}'; checks.append({'name':name,'flows':len(a),'sender_receiver_audit':audit[name]['all_complete']})
# Original JSON manifests retain full Python float precision (CSV parser may
# round last bits). Compare the packaged immutable TSV against original JSON.
with tarfile.open(ROOT/'code/native-inputs.tgz') as bundle:
 for name,row in audit.items():
  if name.startswith('fair-'):continue
  data=bundle.extractfile('plans/'+name+'.tsv').read()
  assert hashlib.sha256(data).hexdigest()==row['plan_sha256'],name
  if name.startswith('pilot-'):continue
  scenario,dataset,seed=name.split('-'); g=oldflows[(oldflows.scenario==scenario)&(oldflows.dataset==dataset)&(oldflows.seed==int(seed))&(oldflows.algorithm=='cubic')].sort_values('id')
  t=pd.read_csv(__import__('io').BytesIO(data),sep=' ',names=['id','src','dst','bytes','offset'])
  assert (t.id.to_numpy()-1==g.id.to_numpy()).all()
  assert (t.src.map(lambda x:'h'+str(x)).to_numpy()==g.src.to_numpy()).all()
  assert (t.dst.map(lambda x:'h'+str(x)).to_numpy()==g.dst.to_numpy()).all()
  assert (t.bytes.to_numpy()==g.bytes.to_numpy()).all()
  assert np.allclose(t.offset,g.offset,rtol=1e-14,atol=1e-14)
pd.DataFrame(checks).to_csv(ROOT/'manifest_audit.csv',index=False)

def save(fig,name):
 for ext in ['png','pdf']:fig.savefig(OUT/f'{name}.{ext}',bbox_inches='tight')
 plt.close(fig)
def grid(metric,label,name,log=False):
 fig,axes=plt.subplots(4,5,figsize=(18,11),constrained_layout=True)
 for i,dataset in enumerate(DATASETS):
  for j,scenario in enumerate(SCENARIOS):
   ax=axes[i,j];part=runs[(runs.dataset==dataset)&(runs.scenario==scenario)];v=part.pivot(index='seed',columns='algorithm',values=metric)
   for _,r in v.iterrows():ax.plot(range(3),r[ALGS],color='#bbb',lw=.6,alpha=.7)
   for k,alg in enumerate(ALGS):
    ax.scatter([k]*len(v),v[alg],color=COLORS[alg],s=20,zorder=3);ax.plot([k-.14,k+.14],[v[alg].median()]*2,color='black',lw=2)
   ax.set_xticks(range(3),['CUBIC','DCTCP','HPCC'],fontsize=8);ax.grid(axis='y',alpha=.2)
   if log:
    if metric.startswith('fct'):ax.set_yscale('log')
    else:ax.set_yscale('symlog',linthresh=1)
   if not metric.startswith('fct'):ax.set_ylim(bottom=0)
   if i==0:ax.set_title(scenario)
   if j==0:ax.set_ylabel(dataset+'\n'+label)
 fig.suptitle(label+' | identical per-flow manifests, five paired seeds\nSystem comparison: Linux TCP vs native reliable UDP/HPCC; different experiment dates',fontsize=13);save(fig,name)
for q in [50,95,99]:grid(f'fct_p{q}_ms',f'Per-run FCT p{q} (ms)',f'fct_p{q}',True)
grid('goodput_mbps','Finite-batch payload goodput (Mbit/s)','batch_goodput')
grid('retrans','Retransmitted segments (TCP) / datagrams (HPCC)','retransmissions',True)
grid('late_p99_ms','Per-run launch delay p99 (ms)','launch_delay',True)

# Same ~100ms BFRT measurement method for both dates; no interpolation of peaks.
records=[]
def loadseries(path,block):
 with gzip.open(path,'rt') as f:
  for line in f:
   row=json.loads(line);qs={r['key']['pg_queue']['value']:r['data'] for r in row['queues']}
   for p in row['ports']:
    port=p['key']['$DEV_PORT']['value'];qq=[qs.get(q,{}) for q in range((port-132)*8,(port-131)*8)]
    records.append({'block':block,'time':row['time_epoch'],'port':port,'queue_cells':sum(x.get('usage_cells',0) for x in qq),'tx_bytes':p['data']['$OctetsTransmittedTotal'],'drops':sum(x.get('drop_count_packets',0) for x in qq)})
for b in ['symmetric','asymmetric']:loadseries(RAW/'historical'/f'{b}-series.jsonl.gz','old-'+b)
for directory,b in [('queue-series','hpcc-symmetric'),('queue-asymmetric','hpcc-asymmetric'),('queue-fair-tcp','fair-tcp')]:loadseries(RAW/'switch'/directory/'series.jsonl.gz',b)
series=pd.DataFrame(records);series.to_csv(ROOT/'queue_port_series.csv.gz',index=False,compression='gzip')
def block(r):return ('hpcc-' if r.algorithm=='hpcc' else 'old-')+('asymmetric' if r.scenario=='asymmetric' else 'symmetric')
portmetrics=[]
for r in runs.itertuples():
 for port in [132,133,134]:
  s=series[(series.block==block(r))&(series.port==port)].sort_values('time');a=s[s.time<=r.start_epoch].tail(1);b=s[s.time>=r.end_epoch].head(1)
  if a.empty or b.empty:raise ValueError(('missing counter boundaries',r.run,port))
  a,b=a.iloc[0],b.iloc[0];portmetrics.append({'run':r.run,'port':port,'tx_mbps':(b.tx_bytes-a.tx_bytes)*8/(b.time-a.time)/1e6,'counter_window_s':b.time-a.time,'before_margin_ms':(r.start_epoch-a.time)*1000,'after_margin_ms':(b.time-r.end_epoch)*1000})
pm=pd.DataFrame(portmetrics);pm.to_csv(ROOT/'port_throughput.csv',index=False);runs['port_tx_mbps']=runs.run.map(pm.groupby('run').tx_mbps.sum());grid('port_tx_mbps','Sum of 3 port TX rates (Mbit/s; padded windows)','port_throughput')
for dataset in DATASETS:
 for seed in [11,22,33,44,55]:
  fig,axes=plt.subplots(3,5,figsize=(18,8),constrained_layout=True)
  for j,scenario in enumerate(SCENARIOS):
   for r in runs[(runs.dataset==dataset)&(runs.seed==seed)&(runs.scenario==scenario)].itertuples():
    for i,port in enumerate([132,133,134]):
     s=series[(series.block==block(r))&(series.port==port)&(series.time>=r.start_epoch-.1)&(series.time<=r.end_epoch+.1)];axes[i,j].plot(s.time-r.start_epoch,s.queue_cells*80/1024,'.-',ms=2,lw=.8,color=COLORS[r.algorithm],label=r.algorithm.upper())
   for i in range(3):
    axes[i,j].grid(alpha=.2);axes[i,j].set_ylim(bottom=0)
    if i==0:axes[i,j].set_title(scenario)
    if i==2:axes[i,j].set_xlabel('Seconds from first launch')
    if j==0:axes[i,j].set_ylabel(f'Port {132+i} queue (KiB)')
  axes[0,0].legend();fig.suptitle(f'{dataset}, seed {seed} | ~100ms hardware queue samples, 80 B/cell\nSampled peaks are lower bounds; short RPC batches may have very few samples');save(fig,f'queues_{dataset}_seed{seed}')

fair=pd.DataFrame(summary['fairness']);fair['h1_mbps']=fair.rates_mbps.map(lambda x:x[0]);fair['h2_mbps']=fair.rates_mbps.map(lambda x:x[1]);fair.drop(columns=['tcp_info'],errors='ignore').to_csv(ROOT/'fairness.csv',index=False)
for r in summary['fairness']:
 if r['algorithm']=='dctcp':
  for info in r['tcp_info']:
   assert struct.unpack_from('H',bytes.fromhex(info['tcp_cc_info_hex']))[0]==1,'DCTCP not enabled'
fig,axes=plt.subplots(1,3,figsize=(13,4),constrained_layout=True)
for ax,metric,title in zip(axes,['jain','sum_goodput_mbps','retrans'],['Jain fairness (common receive window)','Sum payload goodput (Mbit/s)','Retransmissions per two-flow run']):
 for k,alg in enumerate(ALGS):
  v=fair[fair.algorithm==alg][metric];ax.scatter([k]*len(v),v,color=COLORS[alg],s=35);ax.plot([k-.15,k+.15],[v.median()]*2,color='black',lw=2)
 ax.set_xticks(range(3),['CUBIC','DCTCP','HPCC']);ax.set_title(title,fontsize=10);ax.grid(axis='y',alpha=.2)
axes[0].set_ylim(.8,1.01);fig.suptitle('Five repeated pairs of 1 GiB flows H1/H2 → H3; receiver-local window 1–5 seconds');save(fig,'fairness_and_steady_goodput')
fig,axes=plt.subplots(5,3,figsize=(15,14),constrained_layout=True)
for i,seed in enumerate([11,22,33,44,55]):
 for j,alg in enumerate(ALGS):
  name=f'fair-{alg}-{seed}';s=np.array(summary['fair_series'][name]['samples']);delta=np.diff(s,axis=0);valid=delta[:,0]>0
  for k,label in [(1,'H1'),(2,'H2')]:axes[i,j].plot(s[1:,0][valid],delta[:,k][valid]*8/delta[:,0][valid]/1e6,label=label,lw=.9)
  axes[i,j].axvspan(1,5,color='gray',alpha=.1);axes[i,j].grid(alpha=.2);axes[i,j].set_ylim(bottom=0)
  if i==0:axes[i,j].set_title(alg.upper())
  if j==0:axes[i,j].set_ylabel(f'Repeat {seed}\nPayload Mbit/s')
  if i==4:axes[i,j].set_xlabel('Receiver seconds from planned start')
axes[0,0].legend();fig.suptitle('Per-flow receiver goodput; ~100ms display samples, raw 10/20ms\nGray interval is the common fairness window; transfer tails are shown');save(fig,'fairness_timeseries')

fig,axes=plt.subplots(1,2,figsize=(12,4),constrained_layout=True)
for i,dataset in enumerate(DATASETS):
 a=hp[hp.dataset==dataset];axes[0].scatter([i]*len(a),a.udp_rcvbuf_errors,s=20,label=dataset);axes[1].scatter([i]*len(a),a.late_max_ms,s=20)
for ax,title in zip(axes,['Host UDP receive-buffer drops per run','Maximum launch delay per run (ms)']):ax.set_xticks(range(4),DATASETS,rotation=15);ax.set_title(title);ax.set_yscale('symlog',linthresh=1);ax.grid(axis='y',alpha=.2)
fig.suptitle('HPCC host limitations are measured separately from switch congestion');save(fig,'hpcc_measurement_quality')
runs.to_csv(ROOT/'runs.csv',index=False)
ratios=[]
for metric in ['fct_p50_ms','fct_p95_ms','fct_p99_ms','goodput_mbps','retrans']:
 p=runs.pivot(index=KEY,columns='algorithm',values=metric);p['metric']=metric;p['hpcc_over_cubic']=p.hpcc/p.cubic.replace(0,np.nan);p['hpcc_over_dctcp']=p.hpcc/p.dctcp.replace(0,np.nan);ratios.append(p.reset_index())
pd.concat(ratios).to_csv(ROOT/'paired_metrics.csv',index=False)
report={'matched_triplets':100,'hpcc_completed_flows':int(hp.all_flows.sum()),'hpcc_retransmissions':int(hp.retrans.sum()),'hpcc_host_rcvbuf_drops':int(hp.udp_rcvbuf_errors.sum()),'hpcc_checksum_errors':int(hp.udp_checksum_errors.sum()),'fairness_medians':fair.groupby('algorithm')[['jain','sum_goodput_mbps','retrans']].median().to_dict('index'),'figures':len(list(OUT.glob('*.png')))}
(ROOT/'analysis.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
