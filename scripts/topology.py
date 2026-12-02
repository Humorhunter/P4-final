#!/usr/bin/env python3
"""仅管理既有三端地址和产生流量计划，不创建容器或改默认路由。"""
import argparse
import hashlib
import ipaddress
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / 'topologies/three-host.json'


def load_config(path=DEFAULT_CONFIG):
    cfg = json.loads(Path(path).read_text())
    hosts = cfg['hosts']
    if set(hosts) != {'h1', 'h2', 'h3'}:
        raise ValueError('This topology is restricted to the existing h1/h2/h3')
    ips, ports = set(), set()
    for host in hosts.values():
        ip = ipaddress.IPv4Interface(f"{host['ip']}/{host['prefix']}")
        if ipaddress.IPv4Address(host['gateway']) not in ip.network:
            raise ValueError('Gateway outside subnet')
        ips.add(host['ip']); ports.add(host['dev_port'])
    if len(ips) != 3 or len(ports) != 3:
        raise ValueError('IP addresses and device ports must be distinct')
    return cfg


def run_json(args):
    return json.loads(subprocess.check_output(args, text=True))


def prepare_host(cfg, name, apply=False):
    """先检查 MAC 和路由冲突，确认后仅添加缺失项。"""
    h = cfg['hosts'][name]
    dev = h['interface']
    links = run_json(['ip', '-j', 'address', 'show', 'dev', dev])
    if len(links) != 1 or links[0]['address'].lower() != h['mac'].lower():
        raise ValueError('Host MAC differs from static switch table; stop and reconcile')
    if 'UP' not in links[0]['flags']:
        raise ValueError('Interface is down; check platform/port state first')
    addrs = links[0]['addr_info']
    for a in addrs:
        if a.get('local') == h['ip'] and a.get('prefixlen') != h['prefix']:
            raise ValueError('Existing experiment address has a conflicting prefix')
    routes = run_json(['ip', '-j', 'route', 'show', 'table', 'main'])
    commands = []
    if not any(a.get('local') == h['ip'] for a in addrs):
        commands.append(['ip', 'addr', 'add', f"{h['ip']}/{h['prefix']}", 'dev', dev])
    for peer_name, peer in cfg['hosts'].items():
        if peer_name == name:
            continue
        dst = str(ipaddress.ip_network(f"{peer['ip']}/{peer['prefix']}", strict=False))
        existing = [r for r in routes if r.get('dst') == dst]
        if existing and not all(r.get('gateway') == h['gateway'] and r.get('dev') == dev for r in existing):
            raise ValueError(f'Conflicting route to {dst}; refusing to replace it')
        if not existing:
            commands.append(['ip', 'route', 'add', dst, 'via', h['gateway'], 'dev', dev])
    print(json.dumps({'host': name, 'apply': apply, 'commands': commands}, indent=2))
    if apply:
        for cmd in commands:
            subprocess.run(cmd, check=True)
    return commands


def make_plan(cfg, scenario, seconds=10, parallel=1, burst_bytes=65536):
    if seconds <= 0 or parallel < 1 or burst_bytes < 1:
        raise ValueError('Positive duration, parallelism and burst size required')
    names = sorted(cfg['hosts'])
    phases = []
    all_pairs = [(s, d) for s in names for d in names if s != d]
    if scenario == 'fanin':
        phases = [('hot-h3', [('h1', 'h3'), ('h2', 'h3')])]
    elif scenario == 'all-to-all':
        phases = [('all-to-all', all_pairs)]
    elif scenario == 'hotspot':
        # 一轮结束并留出间隔后启动下一轮；不改变已有连接的目的地。
        phases = [('hot-' + dst, [(s, dst) for s in names if s != dst]) for dst in ['h3', 'h2', 'h1']]
    elif scenario == 'incast':
        phases = [('incast-h3', [('h1', 'h3'), ('h2', 'h3')])]
    else:
        raise ValueError('Unknown scenario')
    flows = []
    for index, (phase, pairs) in enumerate(phases):
        for src, dst in pairs:
            # 每个源目的对独占一个 server，规避 iperf3 单 server 并发限制。
            port = 5200 + names.index(src) * 3 + names.index(dst)
            flow = {'flow_id': f'{index}-{src}-{dst}', 'phase': phase,
                    'src': src, 'dst': dst, 'port': port, 'parallel': parallel,
                    'start_offset_seconds': index * (seconds + 3)}
            if scenario == 'incast':
                flow['bytes_per_stream'] = burst_bytes
            else:
                flow['duration_seconds'] = seconds
            flows.append(flow)
    return {'schema_version': 1, 'scenario': scenario,
            'topology_sha256': hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest(),
            'hosts': cfg['hosts'], 'start_tolerance_seconds': cfg['start_tolerance_seconds'],
            'flows': flows,
            'notes': 'Synthetic topology smoke test, not public-CDF workload or a multi-hop experiment.'}


def check_host(cfg, name, output):
    """每个 Host 检查两条正向路径；三个 Host 均执行即覆盖六个方向。"""
    h = cfg['hosts'][name]
    if prepare_host(cfg, name):
        raise ValueError('Missing addresses/routes; apply host preparation first')
    records = []
    for peer_name, peer in cfg['hosts'].items():
        if peer_name == name: continue
        routes = run_json(['ip', '-j', 'route', 'get', peer['ip'], 'from', h['ip']])
        valid = bool(routes) and all(r.get('dev') == h['interface'] and r.get('gateway') == h['gateway'] for r in routes)
        result = subprocess.run(['ping','-I',h['ip'],'-c','3','-W','2',peer['ip']], text=True, capture_output=True, timeout=15) if valid else None
        records.append({'src':name,'dst':peer_name,'route':routes,'route_ok':valid,
                        'returncode':result.returncode if result else None,
                        'stdout':result.stdout if result else '', 'stderr':result.stderr if result else ''})
    out = Path(output); out.parent.mkdir(parents=True,exist_ok=True)
    with out.open('x') as f: json.dump(records,f,indent=2);f.write('\n')
    if any(not r['route_ok'] or r['returncode'] != 0 for r in records):
        raise RuntimeError('Connectivity check failed; inspect saved evidence')


def verify_data():
    folder = ROOT / 'workloads/hpcc'
    manifest = json.loads((folder / 'manifest.json').read_text())
    for record in manifest['files']:
        raw = (folder / record['file']).read_bytes()
        if hashlib.sha256(raw).hexdigest() != record['sha256']:
            raise ValueError('Hash mismatch: ' + record['file'])
        rows = [tuple(map(float, line.split())) for line in raw.decode().splitlines() if line.strip()]
        if rows[0][1] != 0 or rows[-1][1] != 100 or not all(a[0] < b[0] and a[1] < b[1] for a,b in zip(rows, rows[1:])):
            raise ValueError('Invalid CDF: ' + record['file'])
        print(record['file'] + ': checksum and CDF verified')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default=str(DEFAULT_CONFIG))
    sub = parser.add_subparsers(dest='command', required=True)
    host = sub.add_parser('host'); host.add_argument('name', choices=['h1','h2','h3']); host.add_argument('--apply', action='store_true')
    check = sub.add_parser('check-host'); check.add_argument('name', choices=['h1','h2','h3']); check.add_argument('--output',required=True)
    plan = sub.add_parser('plan'); plan.add_argument('scenario', choices=['fanin','all-to-all','hotspot','incast'])
    plan.add_argument('--seconds', type=int, default=10); plan.add_argument('--parallel', type=int, default=1)
    plan.add_argument('--burst-bytes', type=int, default=65536); plan.add_argument('--output', required=True)
    sub.add_parser('verify-data')
    args = parser.parse_args()
    if args.command == 'verify-data':
        verify_data(); return
    cfg = load_config(args.config)
    if args.command == 'host':
        prepare_host(cfg, args.name, args.apply)
    elif args.command == 'check-host':
        check_host(cfg,args.name,args.output)
    else:
        result = make_plan(cfg, args.scenario, args.seconds, args.parallel, args.burst_bytes)
        out = Path(args.output); out.parent.mkdir(parents=True, exist_ok=True)
        with out.open('x') as f:
            json.dump(result, f, indent=2); f.write('\n')
        print(out)

if __name__ == '__main__':
    main()
