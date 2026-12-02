#!/usr/bin/env python3
"""仅采当前三个实验端口和各八个已映射队列，避免无关表全量轮询。"""
import argparse,json,time
from pathlib import Path
from switch_topology import connect,load_config,capture,snapshot
p=argparse.ArgumentParser();p.add_argument('--seconds',type=float,required=True);p.add_argument('--out',required=True);p.add_argument('--client-id',type=int,required=True);a=p.parse_args()
cfg=load_config();gc,iface,info=connect(cfg,a.client_id);out=Path(a.out);out.mkdir(parents=True,exist_ok=False)
try:
 (out/'shaping.json').write_text(json.dumps(snapshot(gc,info,cfg),indent=2));initial=capture(gc,info,cfg);(out/'initial.json').write_text(json.dumps(initial))
 mapping=[r for r in initial['tables']['tf1.tm.queue.map'] if r['data']['dev_port'] in [132,133,134]]
 qt=info.table_get('tf1.tm.counter.queue');pt=info.table_get('$PORT_STAT');keys=[qt.make_key([gc.KeyTuple(k,v['value']) for k,v in r['key'].items()]) for r in mapping];pk=[pt.make_key([gc.KeyTuple('$DEV_PORT',n)]) for n in [132,133,134]]
 deadline=time.monotonic()+a.seconds
 with (out/'series.jsonl').open('x') as f:
  while True:
   begin=time.monotonic();r={'time_epoch':time.time()}
   r['queues']=[{'key':k.to_dict(),'data':d.to_dict()} for d,k in qt.entry_get(gc.Target(device_id=0,pipe_id=1),keys,{'from_hw':True})]
   r['ports']=[{'key':k.to_dict(),'data':{n:v for n,v in d.to_dict().items() if n in ['$OctetsTransmittedTotal','$OctetsReceived','$FramesTransmittedAll','$FramesReceivedAll']}} for d,k in pt.entry_get(gc.Target(device_id=0),pk,{'from_hw':True})]
   r['query_seconds']=time.monotonic()-begin;f.write(json.dumps(r)+'\n');f.flush()
   left=deadline-time.monotonic()
   if left<=0:break
   time.sleep(min(left,max(0,.1-(time.monotonic()-begin))))
 (out/'final.json').write_text(json.dumps(capture(gc,info,cfg)))
finally:iface.tear_down_stream()
