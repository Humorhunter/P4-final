"""Receive a single SHA-pinned lab bundle over the isolated experiment EtherType."""
import hashlib
import json
from pathlib import Path
import re
import socket
import struct
import sys
import time
import zlib

host = int(sys.argv[1])
expected = sys.argv[2]
assert host in (1,2,3) and re.fullmatch('[0-9a-f]{64}',expected)
s = socket.socket(socket.AF_PACKET,socket.SOCK_RAW,socket.htons(0x88b5))
s.bind(('eth0',0x88b5))
mac = bytes.fromhex('02000000000'+str(host))
assert Path('/sys/class/net/eth0/address').read_text().strip().replace(':','')==mac.hex()
cpu = bytes.fromhex('0090fb7d6041')
h=struct.Struct('!6s6sH4sIH')
buf=bytearray()
s.settimeout(2)
end=time.monotonic()+7200
print('BOOT',host,expected,flush=True)
complete=False
while time.monotonic()<end:
    try:
        raw=s.recv(2048)
    except socket.timeout:
        continue
    if len(raw)<h.size:
        continue
    dst,src,k,m,n,l=h.unpack_from(raw)
    if (dst,src,k,m)!=(mac,cpu,0x88b5,b'P630'):
        continue
    cmd=raw[h.size:h.size+l]
    if cmd[:1]==b'+' and 5<len(cmd)<=1400:
        offset=int.from_bytes(cmd[1:5],'big')
        if offset==len(buf) and offset<4000000 and not complete:
            buf.extend(cmd[5:])
    elif cmd==b'!' and not complete:
        if hashlib.sha256(buf).hexdigest()!=expected:
            print('DIGEST MISMATCH',len(buf),flush=True)
            buf.clear()
        else:
            files=json.loads(zlib.decompress(buf))
            for name,data in files.items():
                if not re.fullmatch(r'(plans/)?[a-zA-Z0-9_.-]+\.(py|cpp|tsv|csv)',name):
                    raise ValueError(name)
                f=Path(name)
                f.parent.mkdir(exist_ok=True)
                f.open('xb').write(data.encode())
            print('VERIFIED',len(files),expected,flush=True)
            complete=True
            end=time.monotonic()+2
    reply=json.dumps({'size':len(buf),'ready':complete,'boot':host}).encode()
    s.send((h.pack(cpu,mac,k,m,n,len(reply))+reply).ljust(60,b'\x00'))
if not complete:
    sys.exit(2)
