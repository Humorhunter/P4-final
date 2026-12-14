"""Reconstruct the deterministic 101 probes and verify both observed hashes."""
import csv
import hashlib
import json
import struct
from pathlib import Path
from types import SimpleNamespace
import probe

EVIDENCE = Path(__file__).parent / 'evidence' / '101.tsv'
SLOT = struct.Struct('!HHHHIQQQHH')

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def checksum(data):
    total = sum(struct.unpack('!%dH' % (len(data)//2), data))
    while total >> 16:
        total = (total & 65535) + (total >> 16)
    return (~total) & 65535

def probes():
    with EVIDENCE.open() as infile:
        rows = list(csv.DictReader(infile, delimiter='\t'))
    require(len(rows) == 8, 'missing probe')
    last = None
    for i, row in enumerate(rows):
        require(int(row['index']) == i, 'probe sequence')
        # RX is the original Ethernet frame as observed after the first ASIC.
        eth = bytes.fromhex('0200000000038c1f64691f030800')
        ip = bytes.fromhex('45000540'+row['ip_id']+'40003f11'+row['ip_sum']+'c0a80102c0a80302')
        udp = bytes.fromhex('c3bac350052c'+row['udp_sum'])
        base = struct.pack('!4sBBHQQQHH', b'HPCC', 1, 1, 0, 0x1011061400, i*1200, 0, 1200, 0)
        int1 = bytes.fromhex(row['int1'])
        payload = bytes([i+1])*1200
        rx = eth + ip + udp + base + int1 + bytes(40) + payload
        # TX packet socket records the NIC's UDP offload seed before transmission.
        tx_ip = bytearray(ip)
        tx_ip[8] = 64
        tx_ip[10:12] = bytes(2)
        tx_ip[10:12] = struct.pack('!H',checksum(tx_ip))
        tx = bytes.fromhex('8c1f64691f010200000000010800') + tx_ip + udp[:6] + bytes.fromhex('8a92') + base + bytes(80) + payload
        require(hashlib.sha256(tx).hexdigest() == row['tx_sha256'], 'TX SHA %d'%i)
        require(hashlib.sha256(rx).hexdigest() == row['rx_sha256'], 'RX SHA %d'%i)
        require(checksum(ip)==0 and checksum(int1)==0,'IPv4 or INT checksum')
        require(checksum(ip[12:20]+bytes.fromhex('0011052c')+rx[34:])==0,'UDP checksum')
        hop, port, qid, flags, q, count, ts, cap, _, pad = SLOT.unpack(int1)
        require((hop,port,flags,pad)==(1,134,1,0) and ts and cap,'first slot')
        if last:
            require(((count-last[0])&0xffffffff)==1362 and ts>last[1],'counter delta')
        last = count,ts
        yield rx

def check_h2():
    """The two hashes were computed in the respective live containers."""
    ep = probe.hosts(2,135)
    token = 0x1021351557
    sent, received = hashlib.sha256(),hashlib.sha256()
    slots = (EVIDENCE.parent/'h2-int.txt').read_text().splitlines()
    require(len(slots)==8, 'incomplete H2 measurements')
    def routed(buf, target):
        packet = bytearray(buf)
        packet[:12] = target[1]+target[2]
        packet[22] -= 1
        packet[24:26] = bytes(2)
        struct.pack_into('!H',packet,24,checksum(packet[14:34]))
        return packet
    last = None
    for i, raw in enumerate(slots):
        tx = probe.frame(ep, token, i)
        rx = routed(tx, ep[1])
        rx[78:118] = bytes.fromhex(raw)
        sample, last = probe.validate(rx, ep, 135, token, i, False, last)
        ack = probe.frame(ep, token, i, sample)
        at_src = routed(ack, ep[0])
        for h, a, b in [(sent,tx,at_src),(received,ack,rx)]:
            h.update((json.dumps(dict(index=i,tx=a.hex(),rx=b.hex()))+'\n').encode())
    require(sent.hexdigest()=='e3cd5f5e3de180bdea5b9b1080205e4554b566be7865c94fb1ad20f65b6f39d3','H2 SHA')
    require(received.hexdigest()=='02458b935606daca6665e3d87f2d2cc0287f8ddaddd8d52f6c41caee74253f74','H4 SHA')
    print("101 H2/H4 both JSONL digests verified, 8 single-hop pairs")


if __name__=='__main__':
    for frame in probes():
        print('101 SHA verified seq=%d tx_bytes=%d' % (int.from_bytes(frame[58:66],'big'), SLOT.unpack(frame[78:118])[5]))
    for down,token,src,dst in [(0,0x1011061538,'first-h1','first-h3'),
                               (135,0x1011351533,'spare-h1','spare-h4')]:
        probe.compare(SimpleNamespace(src=1,down=down,token=token,
                                     log=EVIDENCE.parent/(src+'.jsonl'),
                                     receiver_log=EVIDENCE.parent/(dst+'.jsonl')))
    check_h2()
