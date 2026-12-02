#!/usr/bin/env python3
"""按实测发送区间关联交换机计数；队列峰值只写采样最大值。"""
import json,csv,bisect,argparse,statistics
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('root');a=p.parse_args();root=Path(a.root)
rr=list(csv.DictReader((root/'runs.csv').open()));out=[]
for profile in ['symmetric','asymmetric']:
 folder=root/('matrix-'+profile); rows=[json.loads(l) for l in (folder/'series.jsonl').read_text().splitlines()];ts=[r['time_epoch'] for r in rows]
 mapping=json.loads((folder/'initial.json').read_text())['tables']['tf1.tm.queue.map'];qport={(r['key']['pg_id']['value'],r['key']['pg_queue']['value']):r['data']['dev_port'] for r in mapping}
 def portrow(row,n):return next(r['data'] for r in row['ports'] if r['key']['$DEV_PORT']['value']==n)
 def qrows(row,n):return [r['data'] for r in row['queues'] if qport[(r['key']['pg_id']['value'],r['key']['pg_queue']['value'])]==n]
 for run in rr:
  if (run['scenario']=='asymmetric')!=(profile=='asymmetric'):continue
  start=float(run['start_epoch']);end=float(run['end_epoch']);lo=bisect.bisect_right(ts,start)-1;hi=bisect.bisect_left(ts,end)
  assert lo>=0 and hi<len(rows),(run['run'],'not bracketed')
  for port in [132,133,134]:
   first=portrow(rows[lo],port);last=portrow(rows[hi],port);samples=rows[lo:hi+1];q=[sum(x['usage_cells'] for x in qrows(r,port)) for r in samples];drops=sum(x['drop_count_packets'] for x in qrows(rows[hi],port))-sum(x['drop_count_packets'] for x in qrows(rows[lo],port))
   out.append({'run':run['run'],'scenario':run['scenario'],'dataset':run['dataset'],'algorithm':run['algorithm'],'port':port,'observed_drop_counter_delta_not_run_attributable':drops,'sampled_max_cells':max(q),'sampled_mean_cells':statistics.mean(q),'samples':len(samples),'counter_window_seconds':ts[hi]-ts[lo],'before_margin_ms':(start-ts[lo])*1000,'after_margin_ms':(ts[hi]-end)*1000,'observed_tx_bytes_delta':last['$OctetsTransmittedTotal']-first['$OctetsTransmittedTotal']})
 print(profile,'samples',len(rows),'median interval',statistics.median(b-a for a,b in zip(ts,ts[1:])),'max_query',max(r['query_seconds'] for r in rows))
with (root/'queue-runs.csv').open('w') as f:w=csv.DictWriter(f,fieldnames=list(out[0]));w.writeheader();w.writerows(out)
