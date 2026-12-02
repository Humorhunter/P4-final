#!/usr/bin/env python3
"""Check or enable runtime ECN support for DCTCP experiments on a Linux Host."""
import argparse
from pathlib import Path

SYSCTL_ROOT = Path('/proc/sys/net/ipv4')


def _read_state(sysctl_root):
    root = Path(sysctl_root)
    try:
        ecn = (root / 'tcp_ecn').read_text().strip()
        algorithms = (root / 'tcp_available_congestion_control').read_text().split()
    except OSError as exc:
        raise RuntimeError(f'Cannot read TCP sysctls under {root}: {exc}') from exc
    if ecn not in {'0', '1', '2', '3', '4'}:
        raise RuntimeError(f'Unexpected net.ipv4.tcp_ecn value: {ecn!r}')
    if 'dctcp' not in algorithms:
        raise RuntimeError('DCTCP is unavailable in this Host kernel; load/enable the tcp_dctcp module first')
    return {'tcp_ecn': ecn, 'dctcp_available': True}


def check_dctcp_ecn(sysctl_root=SYSCTL_ROOT):
    state = _read_state(sysctl_root)
    if state['tcp_ecn'] not in {'1', '3', '4'}:
        raise RuntimeError('Outgoing ECN is disabled; tcp_ecn=2 only enables incoming ECN. '
                           'Run scripts/dctcp_host.py --enable-ecn on this Host')
    return state


def enable_ecn(sysctl_root=SYSCTL_ROOT):
    state = _read_state(sysctl_root)
    if state['tcp_ecn'] != '1':
        try:
            (Path(sysctl_root) / 'tcp_ecn').write_text('1')
        except OSError as exc:
            raise RuntimeError(f'Cannot enable net.ipv4.tcp_ecn under {sysctl_root}: {exc}') from exc
    return check_dctcp_ecn(sysctl_root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--enable-ecn', action='store_true',
                        help='set runtime net.ipv4.tcp_ecn=1; requires root and does not persist across reboot')
    args = parser.parse_args()
    try:
        state = enable_ecn() if args.enable_ecn else check_dctcp_ecn()
    except RuntimeError as exc:
        parser.error(str(exc))
    print(f"DCTCP available; net.ipv4.tcp_ecn={state['tcp_ecn']}")


if __name__ == '__main__':
    main()
