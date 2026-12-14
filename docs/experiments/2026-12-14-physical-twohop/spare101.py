"""Time-limited 9/3 carrier test. Never modify an existing port."""
import argparse
import signal
import sys
import time

import route101

SPARE = 135
EXPECTED = {132, 133, 134}
PARAMS = {'$SPEED': 'BF_SPEED_10G', '$FEC': 'BF_FEC_TYP_NONE',
          '$PORT_ENABLE': True}


def run(gc, info, args):
    target = gc.Target(device_id=0)
    ports = info.table_get('$PORT')
    key = ports.make_key([gc.KeyTuple('$DEV_PORT', SPARE)])
    hdl = info.table_get('$PORT_HDL_INFO')
    channel = hdl.make_key([gc.KeyTuple('$CONN_ID', 9), gc.KeyTuple('$CHNL_ID', 3)])
    mapped = [d.to_dict()['$DEV_PORT'] for d, _ in
              hdl.entry_get(target, [channel], {'from_hw': False})]
    if mapped != [SPARE]:
        raise ValueError("9/3 mapping mismatch")

    def state():
        return {k.to_dict()['$DEV_PORT']['value']: d.to_dict()
                for d,k in ports.entry_get(target, None, {'from_hw': True})}

    def signature(rows):
        fields = list(PARAMS) + ['$PORT_NAME', '$PORT_UP', '$LOOPBACK_MODE']
        return {i: tuple(row[k] for k in fields)
                for i,row in rows.items() if i in EXPECTED}

    def owned(row):
        return (row.get('$PORT_NAME') == '9/3' and row.get('$LOOPBACK_MODE') == 'BF_LPBK_NONE'
                and all(row.get(k) == v for k,v in PARAMS.items()))

    before = state()
    baseline = signature(before)
    print('BASELINE', baseline, flush=True)
    if set(before) != EXPECTED or any(not v['$PORT_UP'] for v in before.values()):
        raise ValueError("unexpected active ports, no changes")
    for name, key_field in [('ti_get_port_info', 'ig_md.egress_port'),
                            ('ti_forward', 'ig_intr_md.ingress_port'),
                            ('ti_ipv4_lpm', None)]:
        for data,k in info.table_get(name).entry_get(target, None, {'from_hw':False}):
            if ((key_field and k.to_dict()[key_field]['value'] == SPARE)
                    or data.to_dict().get('egress_port') == SPARE):
                raise ValueError("spare in use in "+name)
    fields = [gc.DataTuple('$SPEED',str_val=PARAMS['$SPEED']),
              gc.DataTuple('$FEC',str_val=PARAMS['$FEC']),
              gc.DataTuple('$PORT_ENABLE',bool_val=True)]
    if args.fixed_10g:
        fields.append(gc.DataTuple('$AUTO_NEGOTIATION',str_val='PM_AN_FORCE_DISABLE'))
    data = ports.make_data(fields)
    if not args.test_spare:
        print("PLAN", key.to_dict(), data.to_dict())
        return
    if args.second_ingress and not args.link_confirmed:
        raise ValueError("no permission to install routes without confirmed link")
    if args.link_confirmed and not args.second_ingress:
        raise ValueError("missing upstream dev on 106")
    if args.host4_only and (args.second_ingress or args.link_confirmed):
        raise ValueError("choose either Host 4 or the confirmed 106 uplink")
    if args.observe and (args.link_confirmed or args.host4_only):
        raise ValueError("observation does not change routes")
    added = False
    try:
        ports.entry_add(target, [key], [data])
        added = True
        consecutive = 0
        for n in range(60):
            time.sleep(1)
            rows = state()
            if signature(rows) != baseline:
                raise RuntimeError("existing ports changed")
            if not owned(rows.get(SPARE, {})):
                raise RuntimeError("spare configuration mismatch")
            ready = bool(rows[SPARE]['$PORT_UP'])
            consecutive = consecutive+1 if ready else 0
            if ready or not n%5:
                print("SPARE second=%d up=%d" % (n+1, ready),flush=True)
            if consecutive == 3:
                break
        if consecutive < 3:
            raise RuntimeError("no stable carrier")
        print("CARRIER_ONLY peer unknown",flush=True)
        if args.observe:
            stats = info.table_get('$PORT_STAT')
            sk = stats.make_key([gc.KeyTuple('$DEV_PORT', SPARE)])
            previous = None
            for elapsed in range(args.seconds+1):
                if elapsed:
                    time.sleep(1)
                rows = state()
                if signature(rows) != baseline or not rows[SPARE]['$PORT_UP']:
                    raise RuntimeError("port state changed")
                d = next(iter(stats.entry_get(target,[sk],{'from_hw':True})))[0].to_dict()
                current = (d['$FramesReceivedOK'], d['$FramesTransmittedOK'])
                if previous != current or elapsed % 10 == 0:
                    print('OBSERVE epoch=%d dev=135 rx=%d tx=%d' %
                          (time.time(), *current), flush=True)
                previous = current
        if args.link_confirmed or args.host4_only:
            args.port = SPARE
            route101.run(gc, info, args)
    finally:
        if added:
            rows = state()
            if not owned(rows.get(SPARE, {})):
                raise RuntimeError("9/3 changed externally, inspect manually")
            ports.entry_del(target, [key])
            after = state()
            if signature(after) != baseline or SPARE in after:
                raise RuntimeError("port cleanup not confirmed")
            print("RESTORED", sorted(after), flush=True)


def main():
    sys.path.insert(0, str(route101.ROOT/'scripts'))
    from switch_topology import connect
    p = argparse.ArgumentParser()
    p.add_argument('--test-spare', action='store_true')
    p.add_argument('--observe',action='store_true')
    p.add_argument('--fixed-10g',action='store_true')
    p.add_argument('--host4-only',action='store_true')
    p.add_argument('--link-confirmed', action='store_true')
    p.add_argument('--second-ingress', type=int, choices=(132,133))
    p.add_argument('--seconds', type=int, default=120)
    args = p.parse_args()
    if not 10 <= args.seconds <= 600:
        p.error('window must be 10..600 seconds')

    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,stop)
    signal.signal(signal.SIGHUP,stop)
    gc,client,info = connect(dict(device_id=0,bfrt_address="127.0.0.1:50052",
                                  pipeline="hpcc_int"),14210)
    try:
        run(gc,info,args)
    finally:
        client.tear_down_stream()


if __name__ == '__main__':
    main()
