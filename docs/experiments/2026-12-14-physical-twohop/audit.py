"""Cross-check one paired capture with both port logs. No clock subtraction."""
import argparse
from pathlib import Path
import re

import probe


def delta(samples, dev, label):
    rows = samples.get(dev, [])
    probe.check(len(rows) >= 2, 'missing readings for %s port %d' % (label,dev))
    for a, b in zip(rows, rows[1:]):
        probe.check(all(x <= y for x, y in zip(a,b)), 'counter reset or unordered readings')
    inc = tuple(y-x for x,y in zip(rows[0],rows[-1]))
    probe.check(min(inc) >= probe.N, 'insufficient traffic on %s port %d' % (label,dev))
    print(label, 'dev', dev, 'rx_delta',inc[0], 'tx_delta',inc[1])


def audit101(lines, src, dst='192.168.106.2'):
    probe.check(lines.count('TEMPORARY_ROUTING_READY '+dst)==1, 'wrong route or window')
    probe.check(lines.count('RESTORED [132, 133, 134]') == 1, 'missing 101 cleanup')
    for name in ('ti_ipv4_lpm','ti_set_dst_mac','ti_get_port_info'):
        probe.check(lines.count('restored '+name)==1, 'missing route cleanup')
    stats = {}
    for line in lines:
        m = re.fullmatch(r'STAT phase=(before|after) epoch=(\d+) dev=(\d+) rx_ok=(\d+) tx_ok=(\d+)',line)
        if m:
            epoch, dev, rx, tx = map(int, m.groups()[1:])
            rows = stats.setdefault(dev,[])
            probe.check((m[1],len(rows)) in [('before',0),('after',1)], 'inconsistent 101 window')
            rows.append((rx,tx))
    delta(stats, 131+src, '101')
    delta(stats, 135, '101')


def audit106(lines, down, src):
    up = 265-down
    sender = 'c0a8%02x02' % src
    probe.check('LINKS_UP verify using paired captures' in lines, 'missing 106 readiness')
    probe.check(lines.count('EXIT 0')==1, 'incomplete 106 run')
    probe.check('ROUTE in=%d out=%d src=%s dst=c0a86a02 dmac=020000050002' %
                (up,down,sender) in lines, 'wrong 106 DATA path')
    probe.check('ROUTE in=%d out=%d src=c0a86a02 dst=%s dmac=8c1f64691f04' %
                (down,up,sender) in lines, 'wrong 106 ACK path')
    stats = {}
    for line in lines:
        m = re.fullmatch(r'PORT epoch=(\d+) dev=(\d+) up=1 loopback=0 rx_ok=(\d+) tx_ok=(\d+)',line)
        if m:
            epoch, dev, rx, tx = map(int,m.groups())
            stats.setdefault(dev,[]).append((rx,tx))
    delta(stats, up, '106')
    delta(stats, down, '106')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--src', type=int, choices=(1,2), required=True)
    p.add_argument('--down', type=int, choices=(132,133), required=True)
    p.add_argument('--token',type=lambda s:int(s,0),required=True)
    for name in ('log','receiver_log','switch101','switch106'):
        p.add_argument(name,type=Path)
    args = p.parse_args()
    probe.compare(args)
    audit101(args.switch101.read_text().splitlines(), args.src)
    audit106(args.switch106.read_text(errors='replace').splitlines(), args.down,args.src)
    print('FRAME_AND_COUNTER_CHECKS_OK verify peer wiring and batch provenance independently')


if __name__ == '__main__':
    main()
