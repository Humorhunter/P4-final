"""Private EtherType on the four assigned lab ports, without IP routing changes."""
import hashlib
import json
import os
from pathlib import Path
import socket
import struct
import time

MACS = [bytes.fromhex(s) for s in ('0090fb7d6041','020000000001','020000000002','020000000003')]
ETH = 0x88b5
CHUNK = 1360
HDR = struct.Struct('!6s6sH4sIH')
MAGIC = b'P630'


def digest(buf):
    return hashlib.sha256(buf).hexdigest()


def encode(obj):
    return json.dumps(obj, separators=(',',':')).encode()


def mount(host):
    iface = 'eth0' if host else 'enp4s0f0'
    mac = Path('/sys/class/net',iface,'address').read_text().strip().replace(':','')
    if mac != MACS[host].hex():
        raise ValueError('interface mismatch '+mac)
    sock=socket.socket(socket.AF_PACKET,socket.SOCK_RAW,socket.htons(ETH))
    sock.bind((iface,ETH))
    return sock


def frame(src,dst,serial,payload):
    assert 0<len(payload)<=1450
    raw=HDR.pack(MACS[dst],MACS[src],ETH,MAGIC,serial,len(payload))+payload
    return raw.ljust(60,b'\0')


def receive(sock,me,peer,timeout):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        sock.settimeout(max(.001,end-time.monotonic()))
        raw=sock.recv(2048)
        if len(raw)<HDR.size:
            continue
        dst,src,kind,id_,n,size=HDR.unpack_from(raw)
        if ((dst,src,kind,id_)==(MACS[me],MACS[peer],ETH,MAGIC)
                and 0<size<=1450 and HDR.size+size<=len(raw)):
            return n,raw[HDR.size:HDR.size+size]
    raise socket.timeout()


class Link:
    def __init__(self):
        self.s=mount(0)
        self.next=int.from_bytes(os.urandom(4),'big')

    def send(self,i,payload,attempts=8,timeout=.08):
        self.next=(self.next+1)&0xffffffff
        packet=frame(0,i,self.next,payload)
        for k in range(attempts):
            self.s.send(packet)
            deadline=time.monotonic()+timeout
            while time.monotonic()<deadline:
                try:
                    n,response=receive(self.s,0,i,max(.001,deadline-time.monotonic()))
                except socket.timeout:
                    break
                if n==self.next:
                    return response
        raise TimeoutError('No reply H%d message %r'%(i,payload[:16]))

    def json(self,i,op,*args,**kw):
        result=json.loads(self.send(i,encode([op,*args]),**kw))
        if 'error' in result:
            raise RuntimeError('H%d: %s'%(i,result['error']))
        return result

    def fetch(self,i,job,desc):
        if not (0<desc['bytes']<32*1024**2):
            raise ValueError('archive length')
        parts=[self.send(i,encode(['get',job,k])) for k in range(0,desc['bytes'],CHUNK)]
        raw=b''.join(parts)
        if len(raw)!=desc['bytes'] or digest(raw)!=desc['sha']:
            raise ValueError('host result digest')
        return raw

    def sync(self,i):
        samples=[]
        for _ in range(9):
            t0=time.time()
            t1=self.json(i,'clock')['time']
            t2=time.time()
            samples.append((t2-t0,t1-(t2+t0)/2))
        return min(samples)
