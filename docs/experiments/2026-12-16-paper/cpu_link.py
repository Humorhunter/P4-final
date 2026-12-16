"""Recover the specific 21/0 control link only if the assigned switch lacks carrier."""
from pathlib import Path
import time
from control import DUAL, session, links, require, mapping

nic=Path('/sys/class/net/enp4s0f0')
require((nic/'address').read_text().strip()=='00:90:fb:7d:60:41','interface')
with session(DUAL,16612) as (gc,b):
    row=links(gc,b,True)['64']
    print('before',row)
    require(row['$PORT_NAME']=='21/0' and row['$PORT_ENABLE'],'identity')
    if (nic/'carrier').read_text().strip()!='1':
        t=b.table_get('$PORT')
        k=t.make_key([gc.KeyTuple('$DEV_PORT',64)])
        def set_port(enable):
            t.entry_mod(gc.Target(device_id=0),[k],[t.make_data([gc.DataTuple('$PORT_ENABLE',bool_val=enable)])])
        try:
            set_port(False)
            time.sleep(1.2)
        finally:
            set_port(True)
    for _ in range(28):
        if (nic/'carrier').read_text().strip()=='1' and mapping(gc,b)['64']['$PORT_UP']:
            print('CPU_LINK_UP',mapping(gc,b)['64'])
            break
        time.sleep(.5)
    else: raise RuntimeError('missing carrier')
