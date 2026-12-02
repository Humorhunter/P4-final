#!/usr/bin/env python3
"""按核实过的 Host 配置更新静态目的 MAC，保存旧表项，不重启流水线。"""
import argparse
import ipaddress
import json
from pathlib import Path
from switch_topology import connect, load_config, DEFAULT_CONFIG


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config', default=str(DEFAULT_CONFIG))
    p.add_argument('--client-id', type=int, required=True)
    p.add_argument('--backup', required=True)
    a = p.parse_args()
    cfg = load_config(a.config)
    gc, interface, info = connect(cfg, a.client_id)
    try:
        table = info.table_get('SwitchIngress.ti_set_dst_mac')
        target = gc.Target(device_id=cfg['device_id'])
        keys = [table.make_key([gc.KeyTuple('hdr.ipv4.dst_ip', int(ipaddress.IPv4Address(h['ip'])))])
                for h in cfg['hosts'].values()]
        old = list(table.entry_get(target, keys, {'from_hw': True}))
        if len(old) != len(keys):
            raise RuntimeError('Expected existing static MAC entries for all Hosts')
        # 在写表前保存原值；备份禁止覆盖，避免丢失恢复依据。
        with Path(a.backup).open('x') as f:
            json.dump([{'key': k.to_dict(), 'data': d.to_dict()} for d, k in old], f, indent=2)
        values = [table.make_data([gc.DataTuple('dst_mac', int(h['mac'].replace(':', ''), 16))],
                                 'SwitchIngress.ai_set_dst_mac') for h in cfg['hosts'].values()]
        try:
            table.entry_mod(target, keys, values)
            rows = list(table.entry_get(target, keys, {'from_hw': True}))
            actual = {k.to_dict()['hdr.ipv4.dst_ip']['value']: d.to_dict()['dst_mac'] for d, k in rows}
            expected = {int(ipaddress.IPv4Address(h['ip'])): int(h['mac'].replace(':', ''), 16) for h in cfg['hosts'].values()}
            if actual != expected:
                raise RuntimeError('MAC readback mismatch')
            print(json.dumps([{'key': k.to_dict(), 'data': d.to_dict()} for d, k in rows], indent=2))
        except BaseException:
            table.entry_mod(target, [k for d, k in old], [d for d, k in old])
            raise
    finally:
        interface.tear_down_stream()


if __name__ == '__main__':
    main()
