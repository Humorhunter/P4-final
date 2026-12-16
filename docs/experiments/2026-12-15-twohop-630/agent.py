"""One bounded worker per lab host. Only fixed experiment operations are accepted."""
import csv
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
import zlib

from link import mount, frame, receive, encode, digest, CHUNK

HOST = int(sys.argv[1])
assert HOST in (1,2,3)
PLAN = {int(r['order']):r for r in csv.DictReader(Path('planned-rounds.csv').open())}
assert set(PLAN)==set(range(1,631))


def udp():
    a,b=[l.split()[1:] for l in Path('/proc/net/snmp').read_text().splitlines()
         if l.startswith('Udp:')]
    return dict(zip(a,map(int,b)))


def info():
    return dict(host=HOST,time=time.time(),live_snapshot=1,plan=digest(Path('planned-rounds.csv').read_bytes()),
                binary=digest(Path('hpcc').read_bytes()),
                cc=Path('/proc/sys/net/ipv4/tcp_available_congestion_control').read_text().strip(),
                ecn=Path('/proc/sys/net/ipv4/tcp_ecn').read_text().strip(),udp=udp())


def _tail(path):
    try:
        with path.open('rb') as f:
            header=f.readline(512)
            if not header.endswith(b'\n'):
                return b'', []
            # The writer may be appending. Bound reads to a single observed EOF.
            start=f.tell()
            end=f.seek(0,os.SEEK_END)
            pos=max(start,end-8192)
            f.seek(pos)
            tail=f.read(end-pos).split(b'\n')[:-1]
            if pos!=start:
                tail=tail[1:]
    except FileNotFoundError:
        return b'', []
    return header, tail


def latest_csv(path, ids):
    """Return the header and one newline-terminated record per flow, newest first."""
    header, tail = _tail(path)
    if not header:
        return ''
    chosen={}
    for line in reversed(tail):
        fields=line.split(b',')
        if len(fields)!=header.count(b',')+1 or not fields[1].isdigit():
            continue
        fid=int(fields[1])
        if fid in ids and fid not in chosen:
            chosen[fid]=line+b'\n'
            if len(chosen)==len(ids):
                break
    return (header+b''.join(chosen.values())).decode('ascii')


def latest_snapshot(path, ids, window=.25):
    """Return the newest row per flow plus INT queue min/avg/max over the last window."""
    header, tail = _tail(path)
    if not header:
        return '', {}
    names=[name.decode('ascii','replace') for name in header.rstrip(b'\r\n').split(b',')]
    if len(names)!=header.count(b',')+1 or 'time_s' not in names:
        return '', {}
    tcol=names.index('time_s')
    qcols=[names.index(name) for name in ('q1_cells','q2_cells') if name in names]
    rows={}
    for line in tail:
        fields=line.split(b',')
        if len(fields)!=len(names) or not fields[1].isdigit():
            continue
        fid=int(fields[1])
        if fid not in ids:
            continue
        try:
            stamp=float(fields[tcol])
        except ValueError:
            continue
        rows.setdefault(fid,[]).append((stamp,fields))
    chosen={}
    stats={}
    for fid, samples in rows.items():
        samples.sort(key=lambda sample:sample[0])
        chosen[fid]=b','.join(samples[-1][1])+b'\n'
        cut=samples[-1][0]-window
        graded={}
        for col in qcols:
            values=[]
            for stamp,fields in samples:
                if stamp>=cut:
                    try:
                        values.append(int(fields[col]))
                    except ValueError:
                        pass
            if values:
                graded[names[col]]=dict(min=min(values),avg=sum(values)/len(values),
                                        max=max(values),n=len(values))
        if graded:
            stats[fid]=graded
    return (header+b''.join(chosen.values())).decode('ascii'), stats


class Worker:
    def __init__(self):
        self.proc=None
        self.job=None
        self.archive=None
        self.stopping=False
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
        files={p.name:p.read_text() for p in sorted(self.folder.iterdir()) if p.is_file()}
        self.archive=zlib.compress(encode(dict(meta=self.meta,files=files)),3)
        (self.folder/'result.z').write_bytes(self.archive)
        self.desc=dict(job=self.job,rc=self.proc.returncode,bytes=len(self.archive),
                       sha=digest(self.archive),done=True)
        print('RESULT',self.desc,flush=True)
        self.proc=None

    def start(self,job,order,epoch,live=False):
        if live and (order!=131 or PLAN[order]['algorithm']!='hpcc'):
            raise ValueError('live mode requires HPCC order 131')
        if self.job==job:
            return dict(job=job,started=self.meta['started'])
        if self.proc or not re.fullmatch('[a-z][a-z0-9-]{1,38}',job):
            raise ValueError('job or state')
        row=PLAN[order]
        p=Path('plans')/Path(row['source']).name
        if digest(p.read_bytes())!=row['sha256'] or not .05<epoch-time.time()<3:
            raise ValueError('manifest hash or epoch')
        cc=row['algorithm']
        limit=90 if row['scenario']=='fairness' else 35
        folder=Path('jobs')/job
        folder.mkdir()
        if cc=='hpcc':
            cmd=['./hpcc',str(HOST),str(p),str(epoch),str(folder/'hp'),str(limit)]
        elif cc in ('cubic','dctcp'):
            cmd=[sys.executable,'-B','tcp_replay.py',str(HOST),cc,str(p),str(epoch),
                 str(limit),str(31000+order),str(folder)]
        else:
            raise ValueError('protocol')
        meta=dict(job=job,order=order,host=HOST,sha256=row['sha256'],algorithm=cc,
                  command=cmd,epoch=epoch,udp_begin=udp(),started=time.time())
        with (folder/'run.log').open('xb') as log:
            env=None
            if live:
                env=os.environ.copy()
                env['P4_LIVE_DEMO']='1'
            self.proc=subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT,
                                       stdin=subprocess.DEVNULL,env=env)
        self.deadline=time.monotonic()+limit+6
        self.meta=meta
        self.live=live
        self.job,self.folder,self.archive=job,folder,None
        return dict(job=job,started=meta['started'])

    def reply(self,raw):
        op,*args=json.loads(raw)
        self.recent=time.monotonic()
        if op=='clock':
            return encode(dict(time=time.time()))
        if op=='info':
            return encode(info())
        if op=='start':
            return encode(self.start(*args,live=False))
        if op=='start_live':
            return encode(self.start(*args,live=True))
        if op=='latest':
            job,=args
            if self.job!=job or not getattr(self,'live',False):
                raise ValueError('not the active demo')
            name='hp-series.csv' if HOST==3 else 'hp-control.csv'
            data,stats=latest_snapshot(self.folder/name,{1,2} if HOST==3 else {HOST})
            reply=encode(dict(data=data,stats=stats))
            if len(reply)>CHUNK:
                raise ValueError('snapshot exceeds frame size')
            return reply
        if op=='tail':
            job,name,offset,limit=args
            if self.job!=job or name not in ('hp-control.csv','hp-series.csv'):
                raise ValueError('tail job or file')
            offset,limit=int(offset),int(limit)
            if offset<0 or limit<1:
                raise ValueError('tail offset or limit')
            path=self.folder/name
            if not path.is_file():
                return encode(dict(offset=offset,data=''))
            with path.open('rb') as f:
                f.seek(offset)
                data=f.read(min(limit,500))
            return encode(dict(offset=offset+len(data),data=data.decode('ascii')))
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
