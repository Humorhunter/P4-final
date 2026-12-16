"""TCP workload replay. Each flow uses a new connection and a delivery receipt."""
import asyncio
import json
from pathlib import Path
import socket
import struct
import sys
import time

H = struct.Struct('!QQ')
DATA = b'x'*65536
IP = {h:'192.168.%d.2'%h for h in range(1,4)}


def algo(s, cc):
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_CONGESTION, cc.encode())
    actual = s.getsockopt(socket.IPPROTO_TCP, socket.TCP_CONGESTION, 32).split(b'\0')[0].decode()
    if actual != cc:
        raise RuntimeError('cc fallback '+actual)


def status(s):
    z = s.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, 256)
    result = dict(ecn=bool(z[5]&8), ecn_seen=bool(z[5]&16),
                  retrans=struct.unpack_from('=I',z,100)[0],
                  retrans_bytes=struct.unpack_from('=Q',z,208)[0] if len(z)>=216 else None)
    if len(z) >= 208:
        result['tcp_bytes_sent'] = struct.unpack_from('=Q',z,200)[0]
    try:
        ext = s.getsockopt(socket.IPPROTO_TCP, 26, 32)
        if len(ext)>=16:
            enabled,ce,alpha,marked,total = struct.unpack_from('=HHIII',ext)
            result.update(enabled=enabled,ce=ce,alpha=alpha,marked=marked,ab_total=total)
    except OSError:
        pass
    return result


async def run(host, cc, plan, epoch, limit, port, folder):
    rows = {}
    for line in Path(plan).read_text().splitlines():
        fid,src,dst,length,offset = line.split()
        rows[int(fid)] = (int(src),int(dst),int(length),float(offset))
    sources = {i:v for i,v in rows.items() if v[0]==host}
    sinks = {i:v for i,v in rows.items() if v[1]==host}
    fairness = len(rows) in (2,3)
    tx,rx,cur,errors,series = {},{},{},[],[]
    done = asyncio.Event()
    if not sinks:
        done.set()
    loop=asyncio.get_running_loop()
    zero=loop.time()+epoch-time.time()

    async def receive(r,w):
        try:
            fid,n = H.unpack(await r.readexactly(H.size))
            src,_,size,_ = sinks[fid]
            s=w.get_extra_info('socket')
            if n!=size or w.get_extra_info('peername')[0]!=IP[src] or fid in rx:
                raise ValueError('unexpected transfer')
            cur[fid]=0
            while cur[fid]<size:
                part=await r.readexactly(min(65536,size-cur[fid]))
                if part!=DATA[:len(part)]:
                    raise ValueError('payload')
                cur[fid]+=len(part)
            end=loop.time()-zero
            w.write(H.pack(fid,size))
            await w.drain()
            rx[fid]=[size,end]
            if len(rx)==len(sinks):
                done.set()
        except Exception as e:
            errors.append('receive '+repr(e))
        finally:
            w.close()

    async def send(fid, v):
        _,dst,n,offset=v
        await asyncio.sleep(max(0,zero+offset-loop.time()))
        start=loop.time()-zero
        s=socket.socket()
        w=None
        try:
            s.setblocking(False)
            s.bind((IP[host],0))
            algo(s,cc)
            await loop.sock_connect(s,(IP[dst],port))
            connected=loop.time()-zero
            r,w=await asyncio.open_connection(sock=s)
            first=loop.time()-zero
            w.write(H.pack(fid,n))
            left=n
            while left:
                size=min(left,len(DATA))
                w.write(DATA[:size])
                left-=size
                await w.drain()
            ack=H.unpack(await r.readexactly(H.size))
            end=loop.time()-zero
            if ack!=(fid,n):
                raise ValueError('receipt')
            info=status(s)
            if cc=='dctcp' and (not info['ecn'] or info.get('enabled')!=1):
                raise RuntimeError('ECN not enabled')
            if cc=='cubic' and info['ecn']:
                raise RuntimeError('ECN negotiation on CUBIC baseline')
            tx[fid]=dict(start=start,connected=connected,first=first,end=end,ack=n,**info)
        except Exception as e:
            errors.append('send %d '%fid+repr(e))
        finally:
            if w:
                w.close()
            else:
                s.close()

    async def sample():
        while not done.is_set():
            if loop.time()>=zero:
                series.append([loop.time()-zero,dict(cur)])
            await asyncio.sleep(.01)

    listen=socket.socket()
    listen.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    algo(listen,cc)
    listen.bind((IP[host],port))
    listen.listen(512)
    listen.setblocking(False)
    server=await asyncio.start_server(receive,sock=listen,backlog=512)
    ready=loop.time()-zero
    print('READY',host,cc,ready,flush=True)
    tasks=[send(i,v) for i,v in sources.items()]+[done.wait()]
    if fairness and sinks:
        tasks.append(sample())
    try:
        await asyncio.wait_for(asyncio.gather(*tasks),max(.1,zero+limit-loop.time()))
    except asyncio.TimeoutError:
        errors.append('timeout')
    finally:
        server.close()
        await server.wait_closed()
    result=dict(ready=ready,tx=tx,rx=rx,errors=errors,series=series)
    (Path(folder)/'tcp.json').write_text(json.dumps(result,separators=(',',':')))
    print('COMPLETE',host,len(tx),len(rx),errors[:3],flush=True)
    return int(bool(errors or len(tx)!=len(sources) or len(rx)!=len(sinks) or ready>=0))


if __name__=='__main__':
    _,host,cc,plan,epoch,limit,port,folder=sys.argv
    sys.exit(asyncio.run(run(int(host),cc,plan,float(epoch),float(limit),int(port),folder)))
