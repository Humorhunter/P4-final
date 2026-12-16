"""One bounded worker per lab host. Only fixed experiment operations are accepted."""
import csv
import json
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
import zlib
import resource
from calibrate import Probe

from link import mount, frame, receive, encode, digest, CHUNK

HOST = int(sys.argv[1])
assert HOST in (1,2,3)
PLAN = {int(r['order']):r for r in csv.DictReader(Path('planned-rounds.csv').open())}
assert set(PLAN)==set(range(1,631))
PLAN.update({int(r['order']):r for r in csv.DictReader(Path('crossing.csv').open())})
assert set(PLAN)==set(range(1,646))


def udp():
    a,b=[l.split()[1:] for l in Path('/proc/net/snmp').read_text().splitlines()
         if l.startswith('Udp:')]
    return dict(zip(a,map(int,b)))


def info():
    return dict(host=HOST,time=time.time(),plan=digest(Path('planned-rounds.csv').read_bytes()),
                binary=digest(Path('hpcc').read_bytes()),cross=digest(Path('crossing.csv').read_bytes()),
                unit=Path('unit.log').read_text().strip(),
                cc=Path('/proc/sys/net/ipv4/tcp_available_congestion_control').read_text().strip(),
                ecn=Path('/proc/sys/net/ipv4/tcp_ecn').read_text().strip(),udp=udp())


class Worker:
    def __init__(self):
        self.proc=None
        self.job=None
        self.archive=None
        self.stopping=False
        self.probe=Probe(HOST)
        self.recent=time.monotonic()
        Path('jobs').mkdir(exist_ok=True)

    def tick(self):
        if not self.proc:
            return
        if self.proc.poll() is None:
            if time.monotonic()<self.deadline:
                return
            self.proc.kill()
            self.proc.wait()
        self.meta.update(rc=self.proc.returncode,udp_end=udp(),finish=time.time())
        end=resource.getrusage(resource.RUSAGE_CHILDREN)
        self.meta['cpu_s']=end.ru_utime+end.ru_stime-self.initial_cpu
        files={p.name:p.read_text() for p in sorted(self.folder.iterdir()) if p.is_file()}
        self.archive=zlib.compress(encode(dict(meta=self.meta,files=files)),3)
        (self.folder/'result.z').write_bytes(self.archive)
        self.desc=dict(job=self.job,rc=self.proc.returncode,bytes=len(self.archive),
                       sha=digest(self.archive),done=True)
        print('RESULT',self.desc,flush=True)
        self.proc=None

    def start(self,job,order,epoch,rtt,caps):
        if self.job==job:
            return dict(job=job,started=self.meta['started'])
        if self.proc or not re.fullmatch('[a-z][a-z0-9-]{1,38}',job):
            raise ValueError('job or state')
        row=PLAN[order]
        p=Path('plans')/Path(row['source']).name
        if digest(p.read_bytes())!=row['sha256'] or not .05<epoch-time.time()<3:
            raise ValueError('manifest hash or epoch')
        cc=row['algorithm']
        limit=90 if row['scenario'] in ('fairness','crossing') else 35
        folder=Path('jobs')/job
        folder.mkdir()
        if cc=='hpcc':
            assert 10<=rtt<=1000 and 1<=len(caps)<=15 and all(0<v<=1250000000 for v in caps)
            cmd=['./hpcc',str(HOST),str(p),str(epoch),str(folder/'hp'),str(limit),
                 '0','0',str(rtt),str(int(row['scenario']=='crossing')),','.join(map(str,caps))]
        elif cc in ('cubic','dctcp'):
            cmd=[sys.executable,'-B','tcp_replay.py',str(HOST),cc,str(p),str(epoch),
                 str(limit),str(31000+order),str(folder)]
        else:
            raise ValueError('protocol')
        meta=dict(job=job,order=order,host=HOST,sha256=row['sha256'],algorithm=cc,
                  command=cmd,epoch=epoch,udp_begin=udp(),started=time.time())
        cpu=resource.getrusage(resource.RUSAGE_CHILDREN)
        self.initial_cpu=cpu.ru_utime+cpu.ru_stime
        with (folder/'run.log').open('xb') as log:
            self.proc=subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT,
                                       stdin=subprocess.DEVNULL)
        self.deadline=time.monotonic()+limit+6
        self.meta=meta
        self.job,self.folder,self.archive=job,folder,None
        return dict(job=job,started=meta['started'])

    def reply(self,raw):
        op,*args=json.loads(raw)
        self.recent=time.monotonic()
        if op=='clock':
            return encode(dict(time=time.time()))
        if op=='info':
            return encode(info())
        if op=='probe' and not self.proc:
            return encode(self.probe.request(*args))
        if op=='start':
            return encode(self.start(*args))
        if op=='status':
            if self.job!=args[0]:
                raise ValueError('wrong job')
            return encode(self.desc if self.archive else dict(job=self.job,done=False))
        if op=='get':
            job,pos=args
            if self.job!=job or not self.archive or not 0<=pos<len(self.archive):
                raise ValueError('result offset')
            return self.archive[pos:pos+CHUNK]
        if op=='ping' and not self.proc:
            dest,=args
            if dest not in {1,2,3}-{HOST}:
                raise ValueError('ping destination')
            r=subprocess.run(['ping','-n','-c','2','-i','0.1','-W','1','192.168.%d.2'%dest],
                             stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=4)
            return encode(dict(rc=r.returncode,out=r.stdout.decode()[:960]))
        if op=='stop' and not self.proc:
            self.probe.close()
            self.stopping=True
            return encode(dict(stopped=HOST))
        raise ValueError('unexpected operation')


if __name__=='__main__':
    worker=Worker()
    sock=mount(HOST)
    print('LISTEN',info(),flush=True)
    end=time.monotonic()+36000
    old=None
    while not worker.stopping and (worker.proc or (time.monotonic()<end and
                                                   time.monotonic()-worker.recent<5400)):
        worker.tick()
        try:
            serial,raw=receive(sock,HOST,0,.04 if worker.proc else 1)
        except socket.timeout:
            continue
        if (serial,raw)!=old:
            old=serial,raw
            try:
                worker.tick()
                response=worker.reply(raw)
            except Exception as exc:
                response=encode(dict(error=repr(exc)[:360]))
        sock.send(frame(HOST,0,serial,response))
    print('STOP',HOST,flush=True)
