"""Offline fixtures only. None of these frames constitute ASIC evidence."""
import contextlib
import io
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import probe as p
import route101 as r
import audit


def acted(frame, ep, down, index, flip=False):
    buf = bytearray(frame)
    dst = ep[0 if flip else 1]
    buf[:12] = dst[1]+dst[2]
    buf[22] = 62 if down in (132,133) else 63
    buf[24:26] = bytes(2)
    struct.pack_into("!H", buf, 24, p.checksum(buf[14:34]))
    if not flip:
        for j, port in enumerate((135,down) if down in (132,133) else (down or 134,)):
            slot = p.SLOT.pack(j+1, port, 0, 1, j, (0xfffffc00+1362*index) % 2**32,
                               ((2**48-500+j*100)+5000*index) % 2**48, 1250000000, 0, 0)
            buf[78+40*j:118+40*j] = slot[:36]+struct.pack("!H",p.checksum(slot))+bytes(2)
    return bytes(buf)


class Wire(unittest.TestCase):
    def test_real_single_hop_not_accepted_as_dual(self):
        root = Path(__file__).parent/'evidence'
        log = (root/'101-host4-h2-route.txt').read_text().splitlines()
        with contextlib.redirect_stdout(io.StringIO()):
            audit.audit101(log, 2, '192.168.101.4')
        with self.assertRaises(ValueError):
            audit.audit101(log, 2)
        with self.assertRaises(ValueError):
            audit.audit106(log, 133, 2)
        with self.assertRaises(ValueError):
            p.compare(NS(src=1,down=133,token=0x1011351533,
                         log=root/'spare-h1.jsonl', receiver_log=root/'spare-h4.jsonl'))

    def test_counter_evidence(self):
        with self.assertRaises(ValueError):
            audit.delta({133:[(10,10),(11,30)]},133,'106')
        with self.assertRaises(ValueError):
            audit.delta({133:[(50,20),(1,1),(100,50)]},133,'106')
        with self.assertRaises(ValueError):
            audit.delta({},133,'106')

    def test_batches(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for src in (1, 2):
                for down in (0,132,133,135):
                    ep = p.hosts(src,down)
                    args = NS(log=root/'src',receiver_log=root/'dst',src=src,down=down,token=97)
                    with args.log.open('w') as s, args.receiver_log.open('w') as d:
                        for i in range(8):
                            tx = p.frame(ep,97,i)
                            rx = acted(tx,ep,down,i)
                            ack = p.frame(ep,97,i,rx[78:158])
                            arx = acted(ack,ep,down,i,True)
                            for f,a,b in [(s,tx,arx),(d,ack,rx)]:
                                print(json.dumps(dict(tx=a.hex(),rx=b.hex(),index=i)),file=f)
                    with contextlib.redirect_stdout(io.StringIO()):
                        p.compare(args)
                    if down in (0,135):
                        args.down = 133
                        with self.assertRaises(ValueError):
                            p.compare(args)
                    else:
                        bad = bytearray(arx)
                        bad[78:158] = acted(p.frame(ep,97,0),ep,down,0)[78:158]
                        with self.assertRaises(ValueError):
                            p.validate(bad,ep,down,97,7,True,[(0,0),(0,0)])
    def test_damage(self):
        ep = p.hosts(1,133)
        rx = acted(p.frame(ep,97,0),ep,133,0)
        _, seen = p.validate(rx,ep,133,97,0,False,None)
        for off in [0,12,22,24,39,44,55,78,100,118,148,157,158,1357]:
            bad = bytearray(rx)
            bad[off] ^= 1
            with self.assertRaises(ValueError):
                p.validate(bad,ep,133,97,0,False,None)
        with self.assertRaises(ValueError):
            p.validate(rx,ep,133,97,0,False,seen)
        with self.assertRaises(ValueError):
            p.validate(rx[:118]+bytes(40)+rx[158:],ep,133,97,0,False,None)


class Row(dict):
    def to_dict(self):
        return dict(self)


class MockTable:
    def __init__(self, journal, name):
        self.journal = journal
        self.name = name
        self.rows = []
        self.corrupt = False
    def make_key(self, kv):
        return Row(kv)
    def make_data(self, kv, action):
        return Row(kv, action_name=action)
    def entry_get(self, target, keys, flags):
        for k,d in self.rows:
            if not keys or k in keys:
                if flags['from_hw'] and self.corrupt:
                    yield Row(d, action_name="wrong"),k
                else:
                    yield Row(d,is_default_entry=False),k
    def entry_add(self, target, keys, data):
        self.rows.append((keys[0],data[0]))
        self.journal.append(('add',self.name))
    def entry_del(self, target, keys):
        self.rows = [(k,d) for k,d in self.rows if k not in keys]
        self.journal.append(('del',self.name))


class Routes(unittest.TestCase):
    def setUp(self):
        self.gc = NS(Target=lambda **kw:kw,KeyTuple=lambda k,v,**kw:(k,dict(value=v,**kw)),
                     DataTuple=lambda k,v:(k,v))
        self.ops = []
        self.names = ['ti_get_port_info','ti_set_dst_mac','ti_ipv4_lpm']
        self.tables = {name:MockTable(self.ops,name) for name in self.names+['$PORT','$PORT_STAT']}
        for dev in (132,133,135):
            self.tables['$PORT_STAT'].rows.append((Row({'$DEV_PORT':dict(value=dev)}),
                  Row({'$FramesReceivedOK':50,'$FramesTransmittedOK':33})))
        self.ports = self.tables['$PORT'].rows
        self.ports.append((Row({'$DEV_PORT':dict(value=135)}),Row({'$PORT_UP':True,'$SPEED':'BF_SPEED_10G'})))
        self.info = NS(table_get=self.tables.__getitem__)
        self.args = NS(port=135, seconds=10, second_ingress=132, link_confirmed=True)
    def invoke(self, effect=None):
        with contextlib.redirect_stdout(io.StringIO()), patch.object(r.time,'sleep',side_effect=effect):
            r.run(self.gc,self.info,self.args)
    def test_rollback(self):
        self.invoke()
        self.assertEqual(self.ops,[('add',n) for n in self.names]+[('del',n) for n in self.names[::-1]])
    def test_no_write(self):
        self.args.link_confirmed = False
        self.invoke()
        self.args.link_confirmed = True
        self.args.port = 134
        with self.assertRaises(ValueError):
            self.invoke()
        self.args.port = 135
        self.ports.clear()
        with self.assertRaises(ValueError):
            self.invoke()
        self.assertFalse(self.ops)
    def test_overlap(self):
        self.tables[self.names[2]].rows.append((Row({'hdr.ipv4.dst_ip':dict(value=r.DST & ~255,prefix_len=24)}),Row(egress_port=134)))
        with self.assertRaises(ValueError):
            self.invoke()
        self.assertFalse(self.ops)
    def test_partial(self):
        self.tables[self.names[1]].corrupt = True
        with self.assertRaises(RuntimeError):
            self.invoke()
        self.assertEqual([self.tables[n].rows for n in self.names],[[],[],[]])
    def test_external_change(self):
        def other_writer(_):
            self.tables[self.names[0]].rows[0][1]['port_mac'] = 1
        with self.assertRaises(RuntimeError):
            self.invoke(other_writer)
        self.assertTrue(self.tables[self.names[0]].rows)
    def test_signal(self):
        with self.assertRaises(KeyboardInterrupt):
            self.invoke(KeyboardInterrupt())
        self.assertEqual([self.tables[n].rows for n in self.names],[[],[],[]])


if __name__ == '__main__':
    unittest.main()
