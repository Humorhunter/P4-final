#!/usr/bin/env python3
"""公开 CDF 的短程 TCP 验证；每逻辑流新建 TCP，接收完整字节后应用回执。"""
import argparse, asyncio, hashlib, json, random, signal, socket, struct, time
from pathlib import Path
H=struct.Struct('!QQ')
CHUNK=b'x'*65536

def generate(a):
    points=[tuple(map(float,line.split())) for line in Path(a.cdf).read_text().splitlines() if line.strip()]
    assert points[0]==(0,0) and points[-1][1]==100
    mean=sum((s0+s1)/2*(p1-p0)/100 for (s0,p0),(s1,p1) in zip(points,points[1:]))
    rng=random.Random(a.seed); rows=[]; offset=0
    for i in range(a.count):
        offset+=rng.expovariate(a.mbps*1e6/(8*mean))
        u=rng.random()*100
        for (s0,p0),(s1,p1) in zip(points,points[1:]):
            if u<=p1:
                size=max(1,int(s0+(s1-s0)*(u-p0)/(p1-p0)));break
        rows.append({'id':i,'src':rng.choice(['h1','h2']),'dst':'h3','bytes':size,'offset':offset})
    data={'cdf':Path(a.cdf).name,'cdf_sha256':hashlib.sha256(Path(a.cdf).read_bytes()).hexdigest(),
          'seed':a.seed,'mean_bytes':mean,'application_offered_mbps':a.mbps,'flows':rows,
          'semantics':'Poisson arrivals; each flow new TCP; FCT from actual connect start to full application receipt ACK'}
    with open(a.out,'x') as f:json.dump(data,f,indent=2)

def algorithm(sock,name):
    sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
    sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_CONGESTION,name.encode())
    actual=sock.getsockopt(socket.IPPROTO_TCP,socket.TCP_CONGESTION,32).split(b'\0')[0].decode()
    if actual!=name:raise RuntimeError('Congestion algorithm differs')
    return actual

async def receiver(a):
    out=Path(a.out);out.mkdir(parents=True,exist_ok=False)
    log=(out/'received.jsonl').open('w'); tasks=set()
    async def handle(r,w):
        row={'peer':w.get_extra_info('peername'),'status':'failed'}
        try:
            fid,size=H.unpack(await r.readexactly(H.size))
            if not 1<=size<=64*1024*1024:raise ValueError('invalid size')
            row.update(id=fid,expected_bytes=size,algorithm=algorithm(w.get_extra_info('socket'),a.algorithm))
            received=0
            while received<size:
                b=await r.readexactly(min(65536,size-received))
                if b!=CHUNK[:len(b)]:raise ValueError('corrupt payload')
                received+=len(b)
            w.write(H.pack(fid,received));await w.drain()
            row.update(status='ok',received_bytes=received)
        except Exception as e:row['error']=repr(e)
        finally:
            row['finished_epoch']=time.time();log.write(json.dumps(row)+'\n');log.flush()
            w.close()
            try:await w.wait_closed()
            except (ConnectionError, OSError):pass
    async def bounded(r,w):
        task=asyncio.current_task();tasks.add(task)
        try:await asyncio.wait_for(handle(r,w),40)
        finally:tasks.discard(task)
    s=socket.socket();s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);algorithm(s,a.algorithm)
    s.bind((a.ip,a.port));s.listen(512);s.setblocking(False)
    server=await asyncio.start_server(bounded,sock=s)
    stop=asyncio.Event();asyncio.get_running_loop().add_signal_handler(signal.SIGTERM,stop.set)
    print('LISTENING',a.ip,a.port,a.algorithm,flush=True)
    await stop.wait();server.close();await server.wait_closed()
    if tasks:await asyncio.gather(*tasks,return_exceptions=True)
    log.close()

async def client(a):
    raw=Path(a.plan).read_bytes();plan=json.loads(raw);out=Path(a.out);out.mkdir(parents=True,exist_ok=False)
    if a.start<time.time()+1:raise ValueError('start must be 3+ seconds in future')
    (out/'plan.json').write_bytes(raw)
    (out/'config.json').write_text(json.dumps(vars(a)))
    loop=asyncio.get_running_loop();base=loop.time()+(a.start-time.time())
    async def flow(f):
        await asyncio.sleep(max(0,base+f['offset']-loop.time()))
        f=dict(f,id=a.run_id*1000000+f['id'])
        row=dict(f,algorithm=a.algorithm,launch_epoch=time.time(),lateness_ms=(loop.time()-base-f['offset'])*1000,status='failed')
        w=None;s=None;begin=time.monotonic_ns()
        async def transfer():
            nonlocal s,w
            s=socket.socket();s.setblocking(False);s.bind((a.ip,0));row['actual_algorithm']=algorithm(s,a.algorithm)
            await loop.sock_connect(s,({'h1':'192.168.1.2','h2':'192.168.2.2','h3':'192.168.3.2'}.get(f['dst'],a.dest),a.port));r,w=await asyncio.open_connection(sock=s)
            w.write(H.pack(f['id'],f['bytes']));sent=0
            while sent<f['bytes']:
                n=min(65536,f['bytes']-sent);w.write(CHUNK[:n]);sent+=n;await w.drain()
            fid,total=H.unpack(await r.readexactly(H.size))
            if fid!=f['id'] or total!=f['bytes']:raise ValueError('receipt mismatch')
            row.update(status='ok',acknowledged_bytes=total,fct_ms=(time.monotonic_ns()-begin)/1e6)
            try:row['tcp_cc_info_hex']=s.getsockopt(socket.IPPROTO_TCP,26,256).hex()
            except OSError:pass
            row['tcp_info_hex']=s.getsockopt(socket.IPPROTO_TCP,socket.TCP_INFO,256).hex()
        try:await asyncio.wait_for(transfer(),15)
        except Exception as e:row['error']=repr(e)
        finally:
            if w:
                w.close()
                try:await w.wait_closed()
                except (ConnectionError, OSError):pass
            elif s:s.close()
        return row
    rows=await asyncio.gather(*(flow(f) for f in plan['flows'] if f['src']==a.host))
    (out/'flows.json').write_text(json.dumps(rows,indent=2)+'\n')
    print(json.dumps({'flows':len(rows),'ok':sum(r['status']=='ok' for r in rows),'bytes':sum(r.get('acknowledged_bytes',0) for r in rows)}))
    if any(r['status']!='ok' for r in rows):raise SystemExit(1)

p=argparse.ArgumentParser();sub=p.add_subparsers(dest='mode',required=True)
g=sub.add_parser('generate');g.add_argument('--cdf',required=True);g.add_argument('--seed',type=int,required=True);g.add_argument('--count',type=int,default=300);g.add_argument('--mbps',type=float,default=1000);g.add_argument('--out',required=True)
for mode in ['serve','run']:
 q=sub.add_parser(mode);q.add_argument('--algorithm',choices=['cubic','dctcp'],required=True);q.add_argument('--ip',required=True);q.add_argument('--port',type=int,default=5400);q.add_argument('--out',required=True)
 if mode=='run':
  q.add_argument('--run-id',type=int,default=0);q.add_argument('--plan',required=True);q.add_argument('--host',required=True);q.add_argument('--dest',default='192.168.3.2');q.add_argument('--start',type=float,required=True)
if __name__=='__main__':
 a=p.parse_args()
 if a.mode=='generate':generate(a)
 else:asyncio.run(receiver(a) if a.mode=='serve' else client(a))
