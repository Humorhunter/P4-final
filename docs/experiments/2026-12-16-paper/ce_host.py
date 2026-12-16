"""Separate bounded diagnostic after the timed trials. H3 records its own test TCP headers."""
import json
from pathlib import Path
import signal
import socket
import subprocess as sp
import sys
import time
import zlib
from link import mount, encode, digest, receive, frame, CHUNK

def start(h,job,epoch):
    assert 1<=job<=40 and .1<epoch-time.time()<4
    path=Path('check-%02d'%job)
    path.mkdir()
    cc='cubic' if job%2==1 else 'dctcp'
    port=35000+job
    track=path/'streams.tsv'
    track.write_text(''.join('%d %d 3 33554432 0.000000\n'%(i,1+(i%2)) for i in range(1,5)))
    cap=None
    if h==3:
        with (path/'dump.log').open('xb') as err:
            cap=sp.Popen(['tcpdump','-p','-ni','eth0','-s','96','-B','8192','-w',str(path/'tcp.pcap'),
                'tcp and port %d and host 192.168.3.2 and (host 192.168.2.2 or host 192.168.1.2)'%port],
                stdout=sp.DEVNULL,stderr=err)
    cmd=[sys.executable,'-B','tcp_replay.py',str(h),cc,str(track),str(epoch),'20',str(port),str(path)]
    with (path/'run.log').open('xb') as log:
        proc=sp.Popen(cmd,stdout=log,stderr=sp.STDOUT)
    return path,cap,proc,cmd

def pack(item):
    path,cap,proc,cmd=item
    if cap:
        time.sleep(.3)
        if cap.poll() is None:cap.send_signal(signal.SIGINT)
        cap.wait(timeout=4)
    result=dict(cmd=cmd,rc=proc.returncode,log=(path/'run.log').read_text(),
        tcp=json.loads((path/'tcp.json').read_text()))
    if cap:
        result.update(dump=(path/'dump.log').read_text(),capture=(path/'tcp.pcap').read_bytes().hex())
    return zlib.compress(encode(result),3)

def worker(h):
    assert h in (1,2,3)
    s=mount(h)
    end=time.monotonic()+3600
    prev=job=item=buf=None
    while time.monotonic()<end:
        try:n,data=receive(s,h,0,.25)
        except socket.timeout:continue
        if (n,data)!=prev:
            prev=n,data
            try:
                op,*args=json.loads(data)
                if op=='info':reply=encode(dict(probe=h))
                elif op=='clock':reply=encode(dict(time=time.time()))
                elif op=='stop' and (not item or item[2].poll() is not None):
                    s.send(frame(h,0,n,encode(dict(stopped=h))))
                    return
                elif op=='test' and (not item or buf):
                    job,epoch=args
                    item=start(h,job,epoch)
                    buf=None
                    reply=encode(dict(test=job))
                elif op=='status' and args==[job]:
                    if item[2].poll() is not None:
                        if not buf:buf=pack(item)
                        reply=encode(dict(done=True,sha=digest(buf),bytes=len(buf)))
                    else:reply=encode(dict(done=False))
                elif op=='get' and args[0]==job and buf:
                    pos=args[1]
                    reply=buf[pos:pos+CHUNK]
                else: raise ValueError('operation')
            except Exception as exc:
                reply=encode(dict(error=repr(exc)[:280]))
        s.send(frame(h,0,n,reply))

if __name__=='__main__':
    worker(int(sys.argv[1]))
