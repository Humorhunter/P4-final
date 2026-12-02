#!/usr/bin/env python3
"""有限字节 TCP 汇聚验证：每连接发送指定字节，接收端核对 SHA256 后回执。"""
import argparse
import concurrent.futures
import hashlib
import json
import socket
import struct
import time
from pathlib import Path
from host_traffic import load_plan

HEADER = struct.Struct('!IQ32s')


def exact(sock, count):
    data = bytearray()
    while len(data) < count:
        part = sock.recv(count-len(data))
        if not part:
            raise EOFError('Connection closed before full record')
        data.extend(part)
    return bytes(data)


def receive(conn, peer, flow):
    """不能只以 TCP 连接成功或发送端 exit=0 判定传输成功。"""
    record = {'flow': flow['flow_id'], 'peer': peer[0], 'status': 'failed'}
    try:
        with conn:
            conn.settimeout(10)
            header = exact(conn, HEADER.size)
            stream, size, digest = HEADER.unpack(header)
            if size != flow['bytes_per_stream'] or stream >= flow['parallel']:
                raise ValueError('Unexpected stream or payload size')
            payload = exact(conn, size)
            actual = hashlib.sha256(payload).digest()
            if actual != digest:
                raise ValueError('Payload digest mismatch')
            conn.sendall(HEADER.pack(stream, len(payload), actual))
            record.update(status='ok', stream=stream, received_bytes=len(payload), sha256=actual.hex())
    except Exception as e:
        record['error'] = str(e)
    return record


def send(plan, flow, stream, epoch):
    payload = bytes(flow['bytes_per_stream'])
    header = HEADER.pack(stream, len(payload), hashlib.sha256(payload).digest())
    record = {'flow': flow['flow_id'], 'src': flow['src'], 'dst': flow['dst'],
              'stream': stream, 'payload_bytes': len(payload), 'status': 'failed'}
    try:
        scheduled = epoch+flow['start_offset_seconds']
        time.sleep(max(0, scheduled-time.time()))
        record['launch_epoch'] = time.time()
        record['launch_lateness_seconds'] = record['launch_epoch']-scheduled
        if record['launch_lateness_seconds'] > plan['start_tolerance_seconds']:
            raise RuntimeError('Late start')
        begin = time.monotonic_ns()
        with socket.socket() as sock:
            sock.settimeout(10)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_CONGESTION, b'cubic')
            sock.bind((plan['hosts'][flow['src']]['ip'], 0))
            sock.connect((plan['hosts'][flow['dst']]['ip'], flow['port']))
            sock.sendall(header+payload)
            if exact(sock, HEADER.size) != header:
                raise ValueError('Receiver acknowledgement mismatch')
        # 本地计时含建连、传输与应用回执，不宣称网络纯 RTT 或精确同步 incast。
        record.update(status='ok', acknowledged_bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest(),
                      connect_to_ack_ns=time.monotonic_ns()-begin)
    except Exception as e:
        record['error'] = str(e)
    return record


def serve(plan, host, timeout):
    flows = [f for f in plan['flows'] if f['dst'] == host]
    listeners = []
    records = []
    try:
        # 所有监听端口先就绪；每个源目的对一个监听器，连接数明确且有超时。
        for flow in flows:
            sock = socket.socket()
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((plan['hosts'][host]['ip'], flow['port']))
            sock.listen(flow['parallel']); sock.settimeout(timeout)
            listeners.append((sock, flow))
        print(json.dumps({'status':'listening', 'host':host, 'ports':[f['port'] for _,f in listeners]}), flush=True)
        def accept_flow(listener, flow):
            futures = []
            with concurrent.futures.ThreadPoolExecutor(max_workers=flow['parallel']) as pool:
                for _ in range(flow['parallel']):
                    conn, peer = listener.accept()
                    if peer[0] != plan['hosts'][flow['src']]['ip']:
                        conn.close(); raise ValueError('Unexpected source')
                    futures.append(pool.submit(receive, conn, peer, flow))
                rows = [f.result() for f in futures]
            if sorted(r.get('stream', -1) for r in rows) != list(range(flow['parallel'])):
                raise ValueError('Missing or duplicate stream')
            return rows
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1,len(listeners))) as pool:
            fs = [pool.submit(accept_flow, s, f) for s, f in listeners]
            for f in fs:
                try: records.extend(f.result())
                except Exception as e: records.append({'status':'failed','error':str(e)})
    finally:
        for s, _ in listeners: s.close()
    return records


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=['serve','run'])
    p.add_argument('--plan', required=True); p.add_argument('--host', required=True)
    p.add_argument('--out', required=True); p.add_argument('--start-at', type=float)
    p.add_argument('--timeout', type=float, default=60)
    a = p.parse_args()
    plan, digest = load_plan(a.plan, a.host)
    if any(not 1 <= f.get('bytes_per_stream', 0) <= 64*1024*1024 for f in plan['flows']):
        p.error('Expected finite byte plan with 1..64MiB per stream')
    if a.timeout <= 0: p.error('Positive timeout required')
    if a.mode=='run' and (a.start_at is None or a.start_at < time.time()+3):
        p.error('Choose a common start at least 3 seconds in the future')
    out = Path(a.out); out.mkdir(parents=True, exist_ok=False)
    (out/'run.json').write_text(json.dumps({'host':a.host,'mode':a.mode,'plan_sha256':digest,'start_at':a.start_at}))
    if a.mode=='serve': rows = serve(plan,a.host,a.timeout)
    else:
        jobs = [(f,s) for f in plan['flows'] if f['src']==a.host for s in range(f['parallel'])]
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1,len(jobs))) as pool:
            fs = [pool.submit(send,plan,f,s,a.start_at) for f,s in jobs]
            rows = [f.result() for f in fs]
    (out/'transfers.json').write_text(json.dumps(rows,indent=2)+'\n')
    print(json.dumps(rows),flush=True)
    if any(r['status']!='ok' for r in rows): raise SystemExit(1)

if __name__=='__main__': main()
