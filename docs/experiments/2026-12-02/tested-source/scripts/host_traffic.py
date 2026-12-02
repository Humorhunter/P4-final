#!/usr/bin/env python3
"""三个既有 Host 共用的 iperf3 拓扑验证执行器（不是 CDF/FCT 执行器）。"""
import argparse
import concurrent.futures
import hashlib
import json
import shutil
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path

import dctcp_host

STOP = threading.Event()


def stop(signum, frame):
    STOP.set()


def end_process(proc):
    # 只结束自己创建的进程，不按名称批量杀进程。
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill(); proc.wait()


def load_plan(path, name):
    raw = Path(path).read_bytes()
    plan = json.loads(raw)
    if plan.get('schema_version') != 1 or name not in plan['hosts']:
        raise ValueError('Unsupported plan or unknown host')
    ids = set()
    for f in plan['flows']:
        if f['flow_id'] in ids or f['src'] == f['dst']:
            raise ValueError('Duplicate ID or self-flow')
        ids.add(f['flow_id'])
        if not 1024 <= f['port'] <= 65535 or f['parallel'] < 1 or f['start_offset_seconds'] < 0:
            raise ValueError('Invalid flow parameters')
        for h in (f['src'], f['dst']):
            if h not in plan['hosts']:
                raise ValueError('Unknown endpoint')
    return plan, hashlib.sha256(raw).hexdigest()


def check_bind(ip, port=0):
    with socket.socket() as sock:
        sock.bind((ip, port))


def serve(plan, name, out):
    ip = plan['hosts'][name]['ip']
    ports = sorted({f['port'] for f in plan['flows'] if f['dst'] == name})
    for port in ports:
        check_bind(ip, port)
    children, files = [], []
    try:
        for port in ports:
            log = (out / f'server-{port}.log').open('w'); files.append(log)
            children.append(subprocess.Popen(['iperf3','-s','-B',ip,'-p',str(port)], stdout=log, stderr=subprocess.STDOUT))
        if not ports:
            print('No receivers needed on this host', flush=True); return
        STOP.wait(0.5)
        if any(p.poll() is not None for p in children):
            raise RuntimeError('Server exited; inspect server logs')
        print(json.dumps({'host': name, 'ip': ip, 'ports': ports, 'pids': [p.pid for p in children],
                          'status': 'processes_started', 'note': 'Verify listeners with ss -ltnp before clients'}), flush=True)
        while not STOP.wait(0.25):
            if any(p.poll() is not None for p in children):
                raise RuntimeError('A server exited unexpectedly')
    finally:
        for p in children: end_process(p)
        for f in files: f.close()


def client_command(plan, flow, algorithm):
    cmd = ['iperf3','-c',plan['hosts'][flow['dst']]['ip'], '-B',plan['hosts'][flow['src']]['ip'],
           '-p',str(flow['port']),'-C',algorithm,'-P',str(flow['parallel']),'-i','1','--json']
    if 'duration_seconds' in flow:
        cmd += ['-t', str(flow['duration_seconds'])]
    else:
        raise ValueError('Finite bursts require burst_traffic.py; iperf -n/-P does not verify per-stream delivery')
    return cmd


def run_flow(plan, flow, algorithm, epoch, out, timeout):
    scheduled = epoch + flow['start_offset_seconds']
    record = {'flow': flow, 'scheduled_epoch': scheduled, 'command': client_command(plan, flow, algorithm)}
    filename = flow['flow_id']
    if '/' in filename or '\\' in filename or filename.startswith('.'):
        raise ValueError('Unsafe flow id')
    proc = None
    try:
        if STOP.wait(max(0, scheduled - time.time())):
            record['status'] = 'cancelled'; return record
        actual = time.time()
        record.update(actual_launch_epoch=actual, launch_lateness_seconds=actual-scheduled)
        if actual-scheduled > plan['start_tolerance_seconds']:
            record['status'] = 'late_start'; return record
        begin = time.monotonic()
        with (out / (filename + '.iperf.json')).open('w') as stdout, (out / (filename + '.stderr')).open('w') as stderr:
            proc = subprocess.Popen(record['command'], stdout=stdout, stderr=stderr)
            deadline = begin + timeout + flow.get('duration_seconds', 0)
            while proc.poll() is None and not STOP.wait(0.05):
                if time.monotonic() > deadline:
                    record['status'] = 'timeout'; break
            if proc.poll() is None:
                record.setdefault('status', 'cancelled'); end_process(proc)
            record['returncode'] = proc.returncode
        record['elapsed_process_seconds'] = time.monotonic()-begin
        record['finished_epoch'] = time.time()
        try:
            data = json.loads((out / (filename + '.iperf.json')).read_text())
            record['iperf_error'] = data.get('error')
            record['end'] = data.get('end', {})
            # process wall time includes startup/handshake; never label this as per-flow FCT.
            record.setdefault('status', 'ok' if proc.returncode == 0 and not data.get('error') and data.get('end', {}).get('sum_received', {}).get('bytes', 0) > 0 else 'failed')
        except (ValueError, OSError):
            record.setdefault('status', 'invalid_output')
    except Exception as e:
        record.update(status='exception', error=str(e))
    finally:
        if proc is not None: end_process(proc)
        (out / (filename + '.meta.json')).write_text(json.dumps(record, indent=2) + '\n')
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['serve','run'])
    parser.add_argument('--plan', required=True); parser.add_argument('--host', required=True, choices=['h1','h2','h3'])
    parser.add_argument('--out', required=True); parser.add_argument('--algorithm', default='cubic', choices=['cubic','dctcp'])
    parser.add_argument('--start-at', type=float, help='Common Unix epoch in seconds; clock sync required')
    parser.add_argument('--timeout', type=float, default=60, help='Extra timeout for each client, seconds')
    args = parser.parse_args()
    if not shutil.which('iperf3'):
        parser.error('iperf3 is required on the Host')
    if args.algorithm == 'dctcp':
        try:
            dctcp_host.check_dctcp_ecn()
        except RuntimeError as exc:
            parser.error(str(exc))
    if args.timeout <= 0:
        parser.error('timeout must be positive')
    plan, digest = load_plan(args.plan, args.host)
    if args.mode == 'run' and any('bytes_per_stream' in f for f in plan['flows']):
        parser.error('Use burst_traffic.py for finite byte plans; iperf is for duration-based tests')
    check_bind(plan['hosts'][args.host]['ip'])
    if args.mode == 'run' and (args.start_at is None or args.start_at < time.time()+3):
        parser.error('--start-at must be at least 3 seconds in the future on this Host')
    out = Path(args.out); out.mkdir(parents=True, exist_ok=False)
    meta = {'host':args.host, 'mode':args.mode, 'plan_sha256':digest, 'start_at':args.start_at,
            'algorithm':args.algorithm, 'clock': 'Unix wall clock for scheduling; local monotonic for elapsed',
            'iperf_version':subprocess.check_output(['iperf3','--version'], text=True, stderr=subprocess.STDOUT)}
    (out/'run.json').write_text(json.dumps(meta,indent=2)+'\n')
    (out/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    for sig in (signal.SIGINT, signal.SIGTERM): signal.signal(sig,stop)
    if args.mode == 'serve':
        serve(plan,args.host,out)
    else:
        flows = [f for f in plan['flows'] if f['src']==args.host]
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1,len(flows))) as pool:
            futures = [pool.submit(run_flow,plan,f,args.algorithm,args.start_at,out,args.timeout) for f in flows]
            result = [f.result() for f in futures]
        (out/'summary.json').write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps({'flows':len(result),'statuses':[r['status'] for r in result]}))
        if any(r['status'] != 'ok' for r in result): raise SystemExit(1)

if __name__ == '__main__':
    main()
