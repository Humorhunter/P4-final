#!/usr/bin/env python3
"""从端口字节差及实际 queue map 汇总硬件观测，队列单位保留 cells。"""
import argparse
import json
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('input')
p.add_argument('--ports', nargs='+', type=int, default=[132,133,134])
a = p.parse_args()
samples = [json.loads(s) for s in Path(a.input).read_text().splitlines()]
last = None
for sample in samples:
    tables = sample['tables']
    if any(isinstance(v, dict) and 'error' in v for v in tables.values()):
        raise RuntimeError('Incomplete hardware sample')
    stats = {r['key']['$DEV_PORT']['value']: r['data'] for r in tables['$PORT_STAT']}
    mapping = {(r['pipe_id'], r['key']['pg_id']['value'], r['key']['pg_queue']['value']): r['data']['dev_port']
               for r in tables['tf1.tm.queue.map']}
    queues = {port: [] for port in a.ports}
    for row in tables['tf1.tm.counter.queue']:
        k = (row['pipe_id'], row['key']['pg_id']['value'], row['key']['pg_queue']['value'])
        port = mapping.get(k)
        if port in queues:
            queues[port].append(row['data'])
    out = {'epoch': sample['time_epoch'], 'query_seconds': sample['query_seconds'], 'ports': {}}
    for port in a.ports:
        q = queues[port]
        d = {'tx_bytes': stats[port]['$OctetsTransmittedTotal'], 'rx_bytes': stats[port]['$OctetsReceived'],
             'queue_usage_cells': sum(r['usage_cells'] for r in q),
             'queue_drop_packets': sum(r['drop_count_packets'] for r in q)}
        if last:
            elapsed = sample['time_epoch']-last['epoch']
            delta = d['tx_bytes']-last['ports'][port]['tx_bytes']
            if elapsed <= 0 or delta < 0:
                raise RuntimeError('Clock or counter reset during series')
            d['tx_mbps'] = delta*8/elapsed/1e6
        out['ports'][port] = d
    print(json.dumps(out))
    last = out
