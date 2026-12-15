"""Raw DATA + ACK probe for a single P4-101 in two-pass mode, v3 only."""
import argparse
import hashlib
import json
from pathlib import Path
import socket
import struct
import time

BASE=struct.Struct('!4sBBHQQQHH')
MSS=1200
PORT=50000


def check(ok,msg):
    if not ok:
        raise ValueError(msg)


def checksum(buf):
    n=sum(struct.unpack('!%dH'%(len(buf)//2),buf))
    while n>>16:
        n=(n&65535)+(n>>16)
    return 65535-n


def address(i):
    return (socket.inet_aton('192.168.%d.2'%i),(0x020000000000+i).to_bytes(6,'big'),
            (0x8c1f64691f00+i).to_bytes(6,'big'))


def packet(src,dst,token,i,echo=None):
    ack=echo is not None
    a,b=(address(dst),address(src)) if ack else (address(src),address(dst))
    base=BASE.pack(b'HPCC',3,2 if ack else 1,0,token,i*MSS,
                   (i+1)*MSS if ack else 0,0 if ack else MSS,0)
    body=base+(echo if ack else bytes(48)+bytes([i%251+1])*MSS)
    udp=struct.pack('!HHHH',PORT,PORT,8+len(body),0)
    pseudo=a[0]+b[0]+b'\0\x11'+udp[4:6]
    ip=struct.pack('!BBHHHBBH4s4s',69,0,28+len(body),0x7100+i,0x4000,64,17,0,a[0],b[0])
    return (a[2]+a[1]+b'\x08\0'+ip[:10]+checksum(ip).to_bytes(2,'big')+ip[12:]+
            udp[:6]+(checksum(pseudo+udp+body) or 65535).to_bytes(2,'big')+body)


def decode(slots,dst):
    check(len(slots)==48,'slot length')
    rows=[]
    for j,p in enumerate([196 if dst==3 else 68,131+dst]):
        s=slots[24*j:24*j+24]
        def at(a,b):
            return int.from_bytes(s[a:b],'big')
        check((s[0],at(2,4),s[4])==(j+1,p,1),'wrong hop '+s.hex())
        check(s[1]==[int(dst==2),8*(dst-1)][j],'physical queue')
        check(checksum(s)==0 and s[1]<32 and at(5,8)<2**19 and at(18,22)>0,'slot checksum/value')
        rows.append((s[1],at(5,8),at(8,12),at(12,18),at(18,22)))
    dt=(rows[1][3]-rows[0][3])%(1<<48)
    check(0<dt<1_000_000_000,'two-pass timestamp order')
    return rows


def validate(buf,src,dst,token,i,ack):
    slots=buf[78:126]
    tx=packet(src,dst,token,i,slots if ack else None)
    peer=address(src if ack else dst)
    check(buf[:12]==peer[1]+peer[2] and len(buf)==len(tx),'L2 or size')
    check(buf[12:22]==tx[12:22] and buf[22]==62 and buf[23]==17,'TTL/header '+str(buf[22]))
    check(buf[26:78]==tx[26:78] and buf[126:]==tx[126:],'DATA/ACK mismatch')
    check(checksum(buf[14:34])==0,'IP checksum')
    check(checksum(buf[26:34]+b'\0\x11'+buf[38:40]+buf[34:])==0,'UDP checksum')
    return slots,decode(slots,dst)


def summarize(rows):
    check(len(rows)>1,'no paired frames')
    peaks=[max(r[h][1] for r in rows) for h in [0,1]]
    dt=[(r[1][3]-r[0][3])%(1<<48) for r in rows]
    step=[]
    for j in range(2):
        cap=rows[0][j][4]
        check(all(r[j][4]==cap for r in rows),'capacity changed')
        diffs=[(b[j][2]-a[j][2])%(1<<32) for a,b in zip(rows,rows[1:])]
        check(all(1326<=d<2**31 for d in diffs),'non-increasing byte register')
        check(all(0<(b[j][3]-a[j][3])%(1<<48)<2**47 for a,b in zip(rows,rows[1:])),
              'time reversed within port')
        step.append(min(diffs))
    print('N',len(rows),'TTL 62 PEAK',*peaks,'TX_STEP',*step,
          'BPS',rows[0][0][4],rows[0][1][4],'DT',min(dt),max(dt))


def live(a):
    import fcntl
    sender=a.mode=='send'
    me=address(a.src if sender else a.dst)
    txs=[packet(a.src,a.dst,a.token,i) for i in range(a.count)] if sender else []
    h=hashlib.sha256()
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as guard, \
            socket.socket(socket.AF_PACKET,socket.SOCK_RAW,socket.htons(0x800)) as wire:
        req=struct.pack('256s',b'eth0')
        check(fcntl.ioctl(guard,0x8915,req)[20:24]==me[0],'host IP')
        check(fcntl.ioctl(guard,0x8927,req)[18:24]==me[1],'host MAC')
        guard.bind((socket.inet_ntoa(me[0]),PORT))
        wire.setsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF,4*1024*1024)
        wire.bind(('eth0',0x800))
        with a.file.open('x') as out:
            print('READY',a.mode,a.src,a.dst,a.token,a.count,flush=True)
            if sender and a.burst:
                for buf in txs:
                    check(wire.send(buf)==len(buf),'send')
            samples=[]
            for i in range(a.count):
                if sender and not a.burst:
                    check(wire.send(txs[i])==len(txs[i]),'send')
                end=time.monotonic()+(100 if i==0 and not sender else 4)
                while True:
                    remain=end-time.monotonic()
                    check(remain>0,'timeout '+str(i))
                    wire.settimeout(remain)
                    buf,sa=wire.recvfrom(2048)
                    if sa[2]!=socket.PACKET_OUTGOING and buf[42:46]==b'HPCC' and buf[50:58]==a.token.to_bytes(8,'big'):
                        break
                slots,row=validate(buf,a.src,a.dst,a.token,i,sender)
                if sender:
                    tx=txs[i]
                else:
                    tx=packet(a.src,a.dst,a.token,i,slots)
                    check(wire.send(tx)==len(tx),'ack')
                samples.append(row)
                h.update(slots)
                out.write(json.dumps(dict(i=i,tx=tx.hex(),rx=buf.hex()))+'\n')
                if sender and not a.burst:
                    time.sleep(.02)
            summarize(samples)
            print('SLOTS_SHA256',h.hexdigest())


def pair(a):
    left,right=[list(map(json.loads,x.read_text().splitlines())) for x in [a.file,a.peer]]
    check(len(left)==len(right)==a.count,'packet count')
    samples=[]
    for i,(s,d) in enumerate(zip(left,right)):
        check(s['i']==d['i']==i,'order')
        check(bytes.fromhex(s['tx'])==packet(a.src,a.dst,a.token,i),'DATA tx')
        slots,rows=validate(bytes.fromhex(d['rx']),a.src,a.dst,a.token,i,False)
        check(bytes.fromhex(d['tx'])==packet(a.src,a.dst,a.token,i,slots),'ACK tx')
        echoed,_=validate(bytes.fromhex(s['rx']),a.src,a.dst,a.token,i,True)
        check(echoed==slots,'modified feedback')
        samples.append(rows)
    summarize(samples)
    return samples


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('mode',choices=('send','recv','pair'))
    p.add_argument('src',type=int,choices=(1,2,3))
    p.add_argument('dst',type=int,choices=(1,2,3))
    p.add_argument('token',type=int)
    p.add_argument('file',type=Path)
    p.add_argument('peer',nargs='?',type=Path)
    p.add_argument('--count',type=int,default=8)
    p.add_argument('--burst',action='store_true')
    a=p.parse_args()
    check(a.src!=a.dst and 0<a.token<2**64 and 2<=a.count<=128,'bounds')
    if a.mode=='pair':
        pair(a)
    else:
        live(a)
