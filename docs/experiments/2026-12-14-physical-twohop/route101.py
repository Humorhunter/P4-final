"""Route a confirmed uplink or the explicitly isolated Host 4 control test."""
import argparse
from ipaddress import IPv4Address
from pathlib import Path
import sys
import time

ROOT = Path('/home/cx-li23/p4-final')
DST = int(IPv4Address("192.168.106.2"))
MAC101 = 0x8c1f64691f04
PROTECTED = {132, 133, 134}

def matches(row, action, values):
    # BFRT adds metadata to the hardware response that make_data may omit.
    return (row.get('action_name') == action and
            not row.get('is_default_entry', False) and
            all(row.get(k) == v for k, v in values.items()))

def run(gc, info, args):
    target = gc.Target(device_id=0)
    def snapshot(stage):
        stats = info.table_get('$PORT_STAT')
        for dev in (132,133,135):
            key = stats.make_key([gc.KeyTuple('$DEV_PORT',dev)])
            data = next(iter(stats.entry_get(target,[key],{'from_hw':True})))[0].to_dict()
            print('STAT phase=%s epoch=%d dev=%d rx_ok=%d tx_ok=%d' %
                  (stage,time.time(),dev,data['$FramesReceivedOK'],data['$FramesTransmittedOK']),
                  flush=True)
    def read(table):
        return [(k.to_dict(), d.to_dict()) for d, k in
                table.entry_get(target, None, {"from_hw": False})]
    def live():
        ports = info.table_get('$PORT')
        return {k.to_dict()['$DEV_PORT']['value']: (d.to_dict().get('$PORT_UP',False),
                                                   d.to_dict().get('$SPEED'))
                for d,k in ports.entry_get(target,None,{"from_hw":True})}
    ports=live()
    print('current ports', ports, flush=True)
    if args.port in PROTECTED or args.port!=135:
        raise ValueError("this version only permits unused 9/3, dev 135")
    host4 = getattr(args, 'host4_only', False)
    if host4 and (args.link_confirmed or args.second_ingress):
        raise ValueError('choose one peer')
    if not host4 and args.second_ingress not in (132, 133):
        raise ValueError("unverified 106 port")
    if not 10 <= args.seconds <= 600:
        raise ValueError("invalid test window")
    dstmac = 0x020000000004 if host4 else 0x020000106000 + args.second_ingress
    dst = int(IPv4Address("192.168.101.4")) if host4 else DST
    port_ip = int(IPv4Address('192.168.101.1' if host4 else '192.168.4.1'))
    # Install the host route last. Delete it first at the end of the window.
    specs = [
        ('ti_get_port_info','ig_md.egress_port',args.port,None,
         'SwitchIngress.ai_get_port_info',{'port_ip':port_ip, 'port_mac':MAC101}),
        ('ti_set_dst_mac','hdr.ipv4.dst_ip',dst,None,
         'SwitchIngress.ai_set_dst_mac',{'dst_mac':dstmac}),
        ('ti_ipv4_lpm','hdr.ipv4.dst_ip',dst,32,
         'SwitchIngress.ai_ipv4_forward',{'egress_port':args.port})
    ]
    prepared=[]
    for name, field, value, prefix, action, kvs in specs:
        table=info.table_get(name)
        for k, d in read(table):
            same=k[field]['value']==value
            if prefix is not None:
                n=k[field]['prefix_len']
                same=(k[field]['value']>>(32-n))==(value>>(32-n))
                if d.get('egress_port')==args.port:
                    raise ValueError('selected port is already used')
            if same: raise ValueError('existing entry in '+name)
        key=table.make_key([gc.KeyTuple(field,value,**({"prefix_len":prefix} if prefix is not None else {}))])
        data=table.make_data([gc.DataTuple(k,v) for k,v in kvs.items()],action)
        prepared.append((name,table,key,data,action,kvs))
        print('plan', name, key.to_dict(), action, kvs, flush=True)
    if ports.get(args.port) != (True, "BF_SPEED_10G"):
        raise ValueError("uplink not UP at 10G, leaving all entries untouched")
    if not args.link_confirmed and not host4:
        print('read-only plan, no changes')
        return
    added=[]
    try:
        for entry in prepared:
            name,table,key,data,action,kvs=entry
            if live().get(args.port) != (True, "BF_SPEED_10G"):
                raise RuntimeError('uplink changed')
            table.entry_add(target,[key],[data])
            added.append(entry)
            actual=list(table.entry_get(target,[key],{"from_hw":True}))
            if len(actual)!=1 or not matches(actual[0][0].to_dict(),action,kvs):
                raise RuntimeError('incomplete readback for '+name)
        snapshot('before')
        print("TEMPORARY_ROUTING_READY", IPv4Address(dst),flush=True)
        time.sleep(args.seconds)
        snapshot('after')
    finally:
        errors=[]
        for name,table,key,data,action,kvs in reversed(added):
            try:
                current=list(table.entry_get(target,[key],{"from_hw":False}))
                if len(current)!=1 or not matches(current[0][0].to_dict(),action,kvs):
                    raise RuntimeError('entry changed, refusing to remove')
                table.entry_del(target,[key])
                if any(k==key.to_dict() for k,d in read(table)):
                    raise RuntimeError('deletion not confirmed')
                print("restored",name,flush=True)
            except Exception as e:
                errors.append((name,str(e)))
        if errors: raise RuntimeError(errors)

if __name__=='__main__':
    import signal
    sys.path.insert(0,str(ROOT/'scripts'))
    from switch_topology import connect
    p=argparse.ArgumentParser()
    p.add_argument('--port',type=int,default=135)
    p.add_argument('--second-ingress',type=int,choices=(132,133),required=True)
    p.add_argument('--seconds',type=int,default=120)
    p.add_argument('--link-confirmed',action='store_true')
    args=p.parse_args()
    if not 10<=args.seconds<=600:p.error('test window must be 10..600 seconds')
    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,stop)
    signal.signal(signal.SIGHUP,stop)
    gc,client,info=connect(dict(device_id=0,bfrt_address="127.0.0.1:50052",pipeline="hpcc_int"),14206)
    try:
        try:
            run(gc,info,args)
        except ValueError as exc:
            sys.exit('BLOCKED: '+str(exc))
    finally:
        client.tear_down_stream()
