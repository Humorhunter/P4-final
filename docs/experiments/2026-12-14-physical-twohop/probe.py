"""Eight bounded, stateless Ethernet probes. No IP/neighbor/route mutations."""
import argparse
import hashlib
import json
import socket
import struct
import time
from pathlib import Path

BASE = struct.Struct("!4sBBHQQQHH")
SLOT = struct.Struct("!HHHHIQQQHH")
PORT = 50000
MSS = 1200
N = 8


def check(ok, why):
    if not ok:
        raise ValueError(why)


def checksum(buf):
    total = sum(x[0] for x in struct.iter_unpack("!H", buf))
    while total >> 16:
        total = (total & 65535) + (total >> 16)
    return 65535 - total


def hosts(src, down):
    check(src in (1, 2) and down in (0, 132, 133, 135), "topology")
    a = (socket.inet_aton("192.168.%d.2" % src),
         (0x020000000000 + src).to_bytes(6, "big"),
         (0x8c1f64691f00 + src).to_bytes(6, "big"))
    if down == 135:
        b = (socket.inet_aton("192.168.101.4"), bytes.fromhex("020000000004"),
             bytes.fromhex("8c1f64691f04"))
    elif down:
        b = (socket.inet_aton("192.168.106.2"), bytes.fromhex("020000050002"),
             (0x020000106000 + down).to_bytes(6, "big"))
    else:
        b = (socket.inet_aton("192.168.3.2"), bytes.fromhex("020000000003"),
             bytes.fromhex("8c1f64691f03"))
    return a, b


def frame(endpoints, token, i, echo=None):
    check(0 <= i < N and 0 < token < 2**64, "batch or index")
    ack = echo is not None
    a, b = endpoints[::-1] if ack else endpoints
    base = BASE.pack(b'HPCC', 1, 2 if ack else 1, 0, token, MSS*i,
                     MSS*(i+1) if ack else 0, 0 if ack else MSS, 0)
    body = base + (echo if ack else bytes(80) + bytes([i+1])*MSS)
    udp = struct.pack("!HHHH", PORT, PORT, len(body)+8, 0)
    pseudo = a[0]+b[0]+b'\x00\x11'+udp[4:6]
    usum = checksum(pseudo+udp+body) or 65535
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, len(body)+28, 0x5100+i,
                     0x4000, 64, 17, 0, a[0], b[0])
    return (a[2]+a[1]+b'\x08\x00'+ip[:10]+struct.pack("!H", checksum(ip))+
            ip[12:]+udp[:6]+struct.pack("!H", usum)+body)


def validate(buf, endpoints, down, token, i, ack, last):
    a, b = endpoints[::-1] if ack else endpoints
    expected = frame(endpoints, token, i, buf[78:158] if ack else None)
    check(len(buf) == len(expected), "length")
    check(buf[:14] == b[1]+b[2]+b'\x08\x00', "link addresses")
    ip = buf[14:34]
    dual = down in (132,133)
    check(ip[8] == (62 if dual else 63), "TTL")
    check(ip[:8] == expected[14:22] and ip[9] == 17 and ip[12:] == a[0]+b[0],
          "IPv4 identity")
    check(checksum(ip) == 0, "IPv4 checksum")
    check(buf[34:78] == expected[34:78] and buf[158:] == expected[158:],
          "UDP/base/payload mismatch")
    check(checksum(ip[12:]+b'\x00\x11'+buf[38:40]+buf[34:]) == 0, "UDP checksum")
    slots = buf[78:158]
    if not dual:
        check(slots[40:] == bytes(40), "unexpected second hop")
    samples = []
    for j, port in enumerate((135, down) if dual else (down or 134,)):
        slot = slots[40*j:40*(j+1)]
        hop, dev, qid, flags, q, tx, ts, cap, _, pad = SLOT.unpack(slot)
        check((hop, dev, flags, pad) == (j+1, port, 1, 0), "slot identity")
        check(0 < ts < 2**48 and tx < 2**32 and 0 < cap <= 1250000000
              and q < 2**19 and qid < 32 and checksum(slot) == 0, "slot values")
        if last:
            old = last[j]
            check(0 < ((ts-old[1]) % 2**48) < 2**47, "stale timestamp")
            check(1362 <= ((tx-old[0]) % 2**32) < 2**31, "byte counter")
        samples.append((tx, ts))
    return slots, samples


def receive(raw, endpoints, args, i, ack, last, wait):
    deadline = time.monotonic()+wait
    a, b = endpoints[::-1] if ack else endpoints
    while time.monotonic() < deadline:
        raw.settimeout(max(0.001, deadline-time.monotonic()))
        buf, address = raw.recvfrom(2048)
        if address[2] == socket.PACKET_OUTGOING or len(buf) < 78:
            continue
        if buf[26:34] != a[0]+b[0] or buf[42:46] != b'HPCC':
            continue
        if buf[50:58] != args.token.to_bytes(8, 'big'):
            continue
        slots, samples = validate(buf, endpoints, args.down, args.token, i, ack, last)
        return buf, slots, samples
    raise TimeoutError("missing index %d" % i)


def run(args):
    import fcntl
    endpoints = hosts(args.src, args.down)
    sender = args.role == 'send'
    local = endpoints[0 if sender else 1]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as guard, \
            socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0800)) as raw:
        req = struct.pack('256s', b'eth0')
        check(fcntl.ioctl(guard, 0x8915, req)[20:24] == local[0], "wrong eth0 IPv4")
        check(fcntl.ioctl(guard, 0x8927, req)[18:24] == local[1], "wrong eth0 MAC")
        guard.bind((socket.inet_ntoa(local[0]), PORT))
        raw.bind(('eth0', 0x0800))
        with args.log.open('x') as out:
            print('READY', args.role, args.src, args.down, hex(args.token), flush=True)
            last = None
            for i in range(N):
                if sender:
                    tx = frame(endpoints, args.token, i)
                    check(raw.send(tx) == len(tx), "short DATA")
                rx, slots, last = receive(raw, endpoints, args, i, sender, last,
                                          100 if not sender and not i else 3)
                if not sender:
                    tx = frame(endpoints, args.token, i, slots)
                    check(raw.send(tx) == len(tx), "short ACK")
                out.write(json.dumps(dict(index=i, tx=tx.hex(), rx=rx.hex()))+'\n')
                out.flush()
                print(i, 'ttl', rx[22], 'int', hashlib.sha256(slots).hexdigest()[:16],
                      'rx', hashlib.sha256(rx).hexdigest(), flush=True)
                if sender:
                    time.sleep(.05)
    print("ENDPOINT_OK", args.role, N, 'compare both logs before accepting')


def compare(args):
    endpoints = hosts(args.src, args.down)
    last = None
    logs = [[json.loads(s) for s in f.read_text().splitlines()] for f in
            (args.log, args.receiver_log)]
    check(all(len(rows) == N for rows in logs), "incomplete logs")
    for i, (s, r) in enumerate(zip(*logs)):
        check(s['index'] == r['index'] == i, "sequence")
        check(bytes.fromhex(s['tx']) == frame(endpoints, args.token, i), "DATA TX")
        prev = last
        slots, last = validate(bytes.fromhex(r['rx']), endpoints, args.down,
                               args.token, i, False, prev)
        check(bytes.fromhex(r['tx']) == frame(endpoints, args.token, i, slots), "ACK TX")
        ack, _ = validate(bytes.fromhex(s['rx']), endpoints, args.down,
                          args.token, i, True, prev)
        check(ack == slots, "ACK changed telemetry")
    print("PAIRED_FRAMES_OK", N, "expected_hops", 2 if args.down in (132,133) else 1,
          "requires independent switch evidence")


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('role', choices=('send', 'recv', 'compare'))
    p.add_argument('--src', type=int, choices=(1, 2), required=True)
    path = p.add_mutually_exclusive_group(required=True)
    path.add_argument('--first-only', dest='down', action='store_const', const=0)
    path.add_argument('--first-spare', dest='down', action='store_const', const=135)
    path.add_argument('--down', type=int, choices=(132, 133))
    p.add_argument('--token', type=lambda s: int(s, 0), required=True)
    p.add_argument('log', type=Path)
    p.add_argument('receiver_log', type=Path, nargs='?')
    args = p.parse_args()
    if not 0 < args.token < 2**64 or (args.role == 'compare') != bool(args.receiver_log):
        p.error("nonzero uint64 batch id and one log per endpoint required")
    if args.role == 'compare':
        compare(args)
    else:
        run(args)
