"""P4-101 only. Check the active program, configure six queue shapers and log readback."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT/'scripts'))
from switch_topology import connect, read_entry, write_entry

BASE = 'hpcc_int'
DUAL = 'perf630'
P = (132,133,134)
LOOPS = (68,196)
ROW = ('ti_get_port_info','ti_set_dst_mac','ti_ipv4_lpm','ti_forward','ti_hpcc_port_capacity')


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


@contextmanager
def session(program, cid):
    gc,client,info = connect(dict(device_id=0, bfrt_address='127.0.0.1:50052',
                                  pipeline=program),cid)
    try:
        yield gc,info
    finally:
        client.tear_down_stream()


def read(gc,b,table,port):
    t = gc.Target(device_id=0, pipe_id=port>>7)
    row = read_entry(gc,b.table_get(table),t,port)
    return {k:v for k,v in row.items() if k not in ('action_name','is_default_entry')}


def mapping(gc,b):
    t = gc.Target(device_id=0)
    fields = ('$PORT_UP','$PORT_ENABLE','$FEC','$SPEED','$LOOPBACK_MODE','$PORT_NAME',
              '$AUTO_NEGOTIATION','$TX_MTU','$RX_MTU')
    return {str(k.to_dict()['$DEV_PORT']['value']):{x:d.to_dict()[x] for x in fields}
            for d,k in b.table_get('$PORT').entry_get(t,None,{'from_hw':True})}


def stats(gc,b):
    t = gc.Target(device_id=0)
    tab = b.table_get('$PORT_STAT')
    keys = [tab.make_key([gc.KeyTuple('$DEV_PORT',p)]) for p in P]
    return {str(k.to_dict()['$DEV_PORT']['value']):[d.to_dict()[x] for x in
            ('$FramesReceivedOK','$FramesTransmittedOK')] for d,k in
            tab.entry_get(t,keys,{'from_hw':True})}


def shape(gc,b):
    return {str(p):[read(gc,b,'tf1.tm.port.sched_cfg',p),
                    read(gc,b,'tf1.tm.port.sched_shaping',p)] for p in P+LOOPS}


def links(gc,b,dual=False):
    ports=mapping(gc,b)
    require(set(ports)==set(map(str,P)) or (dual and set(ports)==set(map(str,P+(64,)))),'unexpected ports '+str(ports))
    for p in P:
        r=ports[str(p)]
        require(r['$PORT_UP'] and r['$SPEED']=='BF_SPEED_10G' and
                r['$PORT_NAME']=='9/%d'%(p-132) and r['$LOOPBACK_MODE']=='BF_LPBK_NONE',
                'port not ready '+str(p))
    for p in LOOPS:
        tab=b.table_get('tf1.pktgen.port_cfg')
        key=tab.make_key([gc.KeyTuple('dev_port',p)])
        cfg=list(tab.entry_get(gc.Target(device_id=0),[key],{'from_hw':False}))[0][0].to_dict()
        require(cfg['recirculation_enable'] and not cfg['pktgen_enable'],'recirculation state')
    return ports


def baseline(gc,b,check_idle):
    ports=links(gc,b)
    target=gc.Target(device_id=0)
    tables={}
    for name in ROW:
        pairs=[(k.to_dict(),d.to_dict()) for d,k in
               b.table_get(name).entry_get(target,None,{'from_hw':False})]
        tables[name]=sorted(pairs,key=lambda pair:json.dumps(pair,sort_keys=True))
    require([len(tables[n]) for n in ROW]==[3,3,3,2,0],'non-default table sizes')
    for i in range(1,4):
        port=131+i
        net=0xc0a80000+(i<<8)
        for idx,kname,value,action,fields in (
           (0,'ig_md.egress_port',port,'ai_get_port_info',
               {'port_mac':0x8c1f64691f00+i,'port_ip':net+1}),
           (1,'hdr.ipv4.dst_ip',net+2,'ai_set_dst_mac',{'dst_mac':0x020000000000+i}),
           (2,'hdr.ipv4.dst_ip',net,'ai_ipv4_forward',{'egress_port':port})):
            require(any(k[kname]['value']==value and (idx!=2 or k[kname]['prefix_len']==24)
                        and d['action_name']=='SwitchIngress.'+action
                        and all(d[x]==v for x,v in fields.items()) for k,d in tables[ROW[idx]]),
                    'changed baseline '+ROW[idx])
    for pin,pout in ((132,133),(133,132)):
        require(any(k['ig_intr_md.ingress_port']['value']==pin and d.get('egress_port')==pout
                    for k,d in tables['ti_forward']),'changed L2')
    shaping=shape(gc,b)
    require(all(not cfg['max_rate_enable'] and rate['unit']=='BPS'
                and rate['max_burst_size']==9216 and rate['max_rate']==(10003999 if int(p) in P else 100040002)
                for p,(cfg,rate) in shaping.items()),'existing shaper')
    if check_idle:
        a=stats(gc,b)
        time.sleep(4)
        z=stats(gc,b)
        require(set(a)==set(z)==set(ports),'incomplete port stats')
        delta={k:[v-u for v,u in zip(z[k],a[k])] for k in a}
        print('IDLE_4S',delta,flush=True)
        require(all(0<=v<=8 for row in delta.values() for v in row),'traffic active')
    qs=qsettings(gc,b)
    require(all(q['cfg']['scheduling_enable'] and not q['cfg']['max_rate_enable']
                and not q['cfg']['min_rate_enable'] for q in qs.values()),'queue already shaped')
    return {'ports':ports,'tables':tables,'shape':shaping,'queue':qs}


# index: (pipe, port group, physical queue in group, device port, destination, hop)
Q = {68:(0,17,0,68,1,1),500:(0,17,1,68,2,1),196:(1,17,0,196,3,1),
     132:(1,1,0,132,1,2),133:(1,1,8,133,2,2),134:(1,1,16,134,3,2)}


def coord(gc,tab,idx):
    pipe,pg,q=Q[idx][:3]
    return (gc.Target(device_id=0,pipe_id=pipe),
            tab.make_key([gc.KeyTuple('pg_id',pg),gc.KeyTuple('pg_queue',q)]))


def qr(gc,b,idx,name,write=None):
    tab=b.table_get('tf1.tm.'+name)
    target,key=coord(gc,tab,idx)
    if write:
        data=tab.make_data([gc.DataTuple(k,bool_val=v) if isinstance(v,bool)
                            else gc.DataTuple(k,v) for k,v in write.items()])
        tab.entry_mod(target,[key],[data])
    return next(tab.entry_get(target,[key],{'from_hw':True}))[0].to_dict()


def qsettings(gc,b):
    out={}
    for idx,(_,pg,q,dev,dst,hop) in Q.items():
        cfg=qr(gc,b,idx,'queue.sched_cfg')
        rate=qr(gc,b,idx,'queue.sched_shaping')
        mapping=qr(gc,b,idx,'queue.map')
        require(mapping['dev_port']==dev and (int(idx==500) in mapping['ingress_qid_list']),
                'queue map '+str((idx,mapping)))
        out[idx]=dict(cfg=cfg,rate=rate,mapping=mapping)
    return out


def crossing(gc,b,enable):
    tab=b.table_get('pipe.Ig.crossing')
    target=gc.Target(device_id=0)
    routes={(132,1,2):(196,0),(133,2,3):(68,1)}
    def read_routes():
        entries={}
        for d,k in tab.entry_get(target,None,{'from_hw':True}):
            keys=k.to_dict()
            spec=tuple(keys[n]['value'] for n in ('ig.ingress_port','h.ip.src','h.ip.dst'))
            data=d.to_dict()
            entries[spec]=(data['loop'],data['q'])
        return entries
    ip=lambda h:0xc0a80002+(h<<8)
    known={(p,ip(s),ip(d)):v for (p,s,d),v in routes.items()}
    old=read_routes()
    require(all(known.get(k)==v for k,v in old.items()),'unknown crossing entry')
    for spec,(port,q) in known.items():
        key=tab.make_key([gc.KeyTuple(n,v) for n,v in zip(
            ('ig.ingress_port','h.ip.src','h.ip.dst'),spec)])
        if enable and spec not in old:
            val=tab.make_data([gc.DataTuple('loop',port),gc.DataTuple('q',q)],'Ig.first')
            tab.entry_add(target,[key],[val])
        elif not enable and spec in old:
            tab.entry_del(target,[key])
    require(read_routes()==(known if enable else {}),'crossing readback')


def configure(gc,b,profile,asymmetric=False):
    links(gc,b,True)
    crossing(gc,b,profile=='both')
    capacities=b.table_get('pipe.Eg.capacities')
    target=gc.Target(device_id=0)
    existing={k.to_dict()['m.idx']['value'] for d,k in
              capacities.entry_get(target,None,{'from_hw':False})}
    require(existing<=set(Q),'unknown capacity rows')
    result={}
    require(profile in ('first','second','both'),'shaping profile')
    codes={}
    for idx,(pipe,pg,q,port,dst,hop) in Q.items():
        slow=[1000000,1500000,2000000][dst-1] if asymmetric else 2000000
        want=slow if hop==(1 if profile=='first' else 2) else slow*2
        if profile=='both':
            want=1000000 if idx in (196,134) else 4000000
        sh=qr(gc,b,idx,'queue.sched_shaping',dict(max_rate=want,max_burst_size=9216))
        cfg=qr(gc,b,idx,'queue.sched_cfg',dict(max_rate_enable=True))
        actual=sh['max_rate']
        require(abs(actual-want)<=want*.03 and cfg['max_rate_enable'] and
                cfg['scheduling_enable'] and not cfg['min_rate_enable'] and sh['unit']=='BPS',
                'queue rate mismatch '+str((idx,want,sh,cfg)))
        key=capacities.make_key([gc.KeyTuple('m.idx',idx)])
        code=codes.setdefault(actual,1+len(codes))
        node=(0x1000|dst) if hop==1 else (0x3000|(dst<<4))
        val=capacities.make_data([gc.DataTuple('speed',code),gc.DataTuple('node',node)],'Eg.set_cap')
        write=capacities.entry_mod if idx in existing else capacities.entry_add
        write(target,[key],[val])
        check=list(capacities.entry_get(target,[key],{'from_hw':True}))
        require(len(check)==1 and check[0][0].to_dict()['speed']==code
                and check[0][0].to_dict()['node']==node,'INT capacity')
        result[idx]=dict(port=port,pipe=pipe,pg=pg,q=q,dst=dst,hop=hop,want=want,readback=sh,
                         cfg=cfg,capacity_Bps=actual*125,code=code,node=node,crossing=profile=='both')
    return result


class Meter:
    def __init__(self,gc,b):
        self.qtab=b.table_get('tf1.tm.counter.queue')
        self.reg=b.table_get('pipe.Eg.bytes')
        self.groups=[]
        for pipe in (0,1):
            t=gc.Target(device_id=0,pipe_id=pipe)
            indices=[i for i,spec in Q.items() if spec[0]==pipe]
            queue_keys=[coord(gc,self.qtab,idx)[1] for idx in indices]
            reg_keys=[self.reg.make_key([gc.KeyTuple('$REGISTER_INDEX',idx)]) for idx in indices]
            self.groups.append((t,queue_keys,reg_keys,{Q[i][1:3]:i for i in indices}))

    def read(self):
        t0=time.time_ns()
        out={}
        for target,qkeys,keys,indices in self.groups:
            for d,k in self.qtab.entry_get(target,qkeys,{'from_hw':True}):
                r=d.to_dict()
                key=k.to_dict()
                idx=indices[(key['pg_id']['value'],key['pg_queue']['value'])]
                out[idx]=[r['usage_cells'],r['watermark_cells'],r['drop_count_packets']]
            for d,k in self.reg.entry_get(target,keys,{'from_hw':True}):
                idx=k.to_dict()['$REGISTER_INDEX']['value']
                values=d.to_dict()['Eg.bytes.f1']
                require(len(values)==1,'per-pipe register readback '+str(values))
                out[idx].append(values[0])
        require(set(out)==set(Q) and all(len(v)==4 for v in out.values()),'missing sample')
        return t0,time.time_ns(),out


def sample(gc,b):
    ports=links(gc,b,True)
    point=Meter(gc,b).read()
    return dict(time_ns=time.time_ns(),ports=ports,stats=stats(gc,b),point=point,
                shape=shape(gc,b),queues=qsettings(gc,b))


def main():
    p=argparse.ArgumentParser()
    p.add_argument('mode',choices=('baseline','sample','first','second'))
    p.add_argument('file',type=Path)
    p.add_argument('--idle',action='store_true')
    a=p.parse_args()
    require(not a.file.exists(),'refuse overwrite')
    with session(BASE if a.mode=='baseline' else DUAL,15321) as (gc,b):
        if a.mode=='baseline':
            result=baseline(gc,b,a.idle)
        else:
            if a.mode!='sample':
                profile=configure(gc,b,a.mode)
            result=sample(gc,b)
            if a.mode!='sample':
                result['configured']=profile
            print('COUNTERS',result['point'])
    with a.file.open('x') as out:
        json.dump(result,out,indent=2,sort_keys=True)
        out.write('\n')
    print('VERIFIED',a.mode,a.file)


if __name__=='__main__':
    main()
