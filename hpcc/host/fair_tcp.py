#!/usr/bin/env python3
"""Two saturated 1 GiB flows; receiver records both byte series on one clock."""
import socket,struct,time,json,pathlib,threading,sys,urllib.request,subprocess
ROOT=pathlib.Path(__file__).resolve().parent;H=struct.Struct('!QQ');CHUNK=b'x'*65536;SIZE=1073741824
host=int(sys.argv[1]);mode=sys.argv[2]
def save(p,x):p.write_text(json.dumps(x,indent=2))
def get(h,n):
 with urllib.request.urlopen(f'http://192.168.{h}.2:18080/{n}',timeout=3) as r:return json.load(r)
def exact(s,n):
 out=b''
 while len(out)<n:
  b=s.recv(n-len(out))
  if not b:raise EOFError()
  out+=b
 return out
def configure(s,alg):
 s.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1);s.setsockopt(socket.IPPROTO_TCP,socket.TCP_CONGESTION,alg.encode());assert s.getsockopt(socket.IPPROTO_TCP,socket.TCP_CONGESTION,32).split(b'\0')[0].decode()==alg;s.settimeout(90)
def stats(s):
 info=s.getsockopt(socket.IPPROTO_TCP,socket.TCP_INFO,256);r={'tcp_info_hex':info.hex(),'retransmissions':struct.unpack_from('I',info,100)[0]}
 try:r['tcp_cc_info_hex']=s.getsockopt(socket.IPPROTO_TCP,26,256).hex()
 except OSError:pass
 return r
def run(job):
 name=job['name'];alg=job['algorithm'];epoch=job['epoch'];d=ROOT/'runs'/name;d.mkdir(exist_ok=False);rows=[];errors=[];samples=[];counts={1:0,2:0};done=threading.Event()
 def receiver(conn):
  try:
   configure(conn,alg);fid,size=H.unpack(exact(conn,16));t=time.time();n=0
   while n<size:
    b=conn.recv(min(65536,size-n))
    if not b or b!=CHUNK[:len(b)]:raise ValueError('payload error')
    n+=len(b);counts[fid]=n
   conn.sendall(H.pack(fid,n));rows.append({'id':fid,'bytes':n,'start_epoch':t,'end_epoch':time.time(),'status':'ok',**stats(conn)})
  except Exception as e:errors.append(repr(e))
  finally:conn.close()
 def sampler():
  while not done.wait(.02):samples.append({'epoch':time.time(),**{str(k):v for k,v in counts.items()}})
 if host==3:
  s=socket.socket();s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);configure(s,alg);s.bind(('192.168.3.2',5400));s.listen(8);threads=[];mon=threading.Thread(target=sampler);mon.start()
  try:
   for _ in range(2):c,_=s.accept();t=threading.Thread(target=receiver,args=(c,));threads.append(t);t.start()
   for t in threads:t.join()
  except Exception as e:errors.append(repr(e))
  finally:s.close();done.set();mon.join();samples.append({'epoch':time.time(),**{str(k):v for k,v in counts.items()}})
  save(d/'receiver-series.json',samples)
 else:
  s=socket.socket();configure(s,alg);s.bind((f'192.168.{host}.2',0));time.sleep(max(0,epoch-time.time()));t=time.time()
  try:
   s.connect(('192.168.3.2',5400));s.sendall(H.pack(host,SIZE));n=0
   while n<SIZE:b=CHUNK[:min(65536,SIZE-n)];s.sendall(b);n+=len(b)
   fid,total=H.unpack(exact(s,16));assert (fid,total)==(host,SIZE)
   rows.append({'id':host,'bytes':SIZE,'start_epoch':t,'end_epoch':time.time(),'status':'ok',**stats(s)})
  except Exception as e:errors.append(repr(e))
  finally:s.close()
 result={'name':name,'algorithm':alg,'host':host,'status':'done','epoch':epoch,'rows':rows,'errors':errors,'rc':int(bool(errors))};save(d/f'h{host}-tcp.json',result);save(ROOT/f'fair-status-h{host}.json',result);print(json.dumps(result),flush=True)
if mode=='worker':
 last=None;save(ROOT/f'fair-status-h{host}.json',{'status':'ready'})
 while True:
  try:job=get(1,'fair-control.json')
  except Exception:time.sleep(.2);continue
  if job.get('stop'):break
  if job.get('name') and job['name']!=last:last=job['name'];run(job)
  time.sleep(.1)
else:
 for seed in [11,22,33,44,55]:
  for alg in (['cubic','dctcp'] if seed in [11,33,55] else ['dctcp','cubic']):
   job={'name':f'fair-{alg}-{seed}','algorithm':alg,'epoch':time.time()+3};save(ROOT/'fair-control.json',job);run(job);deadline=time.monotonic()+100;statuses={1:get(1,'fair-status-h1.json')}
   while len(statuses)<3 and time.monotonic()<deadline:
    for h in [2,3]:
     try:
      st=get(h,f'fair-status-h{h}.json')
      if st.get('name')==job['name'] and st.get('status')=='done':statuses[h]=st
     except Exception:pass
    time.sleep(.2)
   save(ROOT/'runs'/job['name']/'all-status.json',statuses)
   if len(statuses)!=3 or any(st['rc'] for st in statuses.values()):raise SystemExit('FAIR_FAILED '+job['name'])
   print('FAIR_OK '+job['name'],flush=True)
 print('FAIR_CAMPAIGN_DONE',flush=True)
