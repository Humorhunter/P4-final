"""Bounded packet checks, used only after the measured replay jobs stop."""
import json
from pathlib import Path
import socket
import subprocess
import sys
import time

from link import mount, encode, digest, receive, frame, CHUNK

me=int(sys.argv[1])
assert me in (1,2,3)
sock=mount(me)
end=time.monotonic()+2700
proc=None
last=None
job=None
file=None
while time.monotonic()<end:
    try:
        n,data=receive(sock,me,0,1)
    except socket.timeout:
        continue
    if last!=(n,data):
        last=(n,data)
        try:
            op,*args=json.loads(data)
            if op=='probe':
                src,dst,token=args
                assert src!=dst and {src,dst}<={1,2,3} and me in (src,dst)
                assert isinstance(token,int) and 0<token<2**48
                if job!=token:
                    assert proc is None or proc.poll() is not None
                    job=token
                    mode='send' if me==src else 'recv'
                    file=Path(str(token)+'.jsonl')
                    log=Path(str(token)+'.log')
                    with log.open('xb') as out:
                        proc=subprocess.Popen([sys.executable,'-u','-B','probe.py',mode,
                                               str(src),str(dst),str(token),str(file)],
                                              stdout=out,stderr=subprocess.STDOUT)
                reply=encode(dict(job=job))
            elif op=='status' and args==[job] and proc is not None:
                rc=proc.poll()
                if rc is None:
                    reply=encode(dict(ready=log.read_text().startswith('READY'),done=False))
                elif rc:
                    reply=encode(dict(error=log.read_text()[-430:]))
                else:
                    buf=file.read_bytes()
                    reply=encode(dict(done=True,sha=digest(buf),bytes=len(buf),
                                      log=log.read_text()[-400:]))
            elif op=='get' and args[0]==job and proc.returncode==0:
                pos=args[1]
                reply=buf[pos:pos+CHUNK]
            elif op=='stop' and (proc is None or proc.poll() is not None):
                sock.send(frame(me,0,n,encode(dict(stopped=me))))
                break
            elif op=='info':
                reply=encode(dict(worker=me))
            else:
                raise ValueError('unknown request')
        except Exception as exc:
            reply=encode(dict(error=repr(exc)[:190]))
    sock.send(frame(me,0,n,reply))
