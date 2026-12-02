#!/usr/bin/env python3
"""汇总拓扑冒烟测试；保留各流状态、接收吞吐和启动偏差，不把进程时长当 FCT。"""
import argparse
import json
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('directory', nargs='?', default='results')
a = p.parse_args()
rows = []
for path in sorted(Path(a.directory).glob('*/summary.json')):
    for item in json.loads(path.read_text()):
        flow = item['flow']
        rows.append({'run': path.parent.name, 'flow': flow['flow_id'], 'src': flow['src'],
                     'dst': flow['dst'], 'status': ('invalid_iperf_burst' if 'bytes_per_stream' in flow else item['status']),
                     'received_mbps': item.get('end', {}).get('sum_received', {}).get('bits_per_second', 0)/1e6,
                     'retransmits': item.get('end', {}).get('sum_sent', {}).get('retransmits'),
                     'launch_lateness_seconds': item.get('launch_lateness_seconds')})
print(json.dumps(rows, indent=2))
if any(r['status'] != 'ok' for r in rows):
    raise SystemExit(1)
