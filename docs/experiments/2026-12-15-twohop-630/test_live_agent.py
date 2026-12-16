import json
import sys
import tempfile
import unittest
from pathlib import Path

_saved_argv = sys.argv
sys.argv = ['agent.py', '1']
from agent import Worker, latest_csv, latest_snapshot
sys.argv = _saved_argv


class LiveAgentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.worker = Worker.__new__(Worker)
        self.worker.job = 'demo'
        self.worker.folder = Path(self.temp.name)
        self.worker.recent = 0

    def tearDown(self):
        self.temp.cleanup()

    def test_tail_is_bounded_and_advances_offset(self):
        payload = b'x' * 700
        (self.worker.folder / 'hp-control.csv').write_bytes(payload)

        first = json.loads(self.worker.reply(json.dumps(
            ['tail', 'demo', 'hp-control.csv', 0, 900]).encode()))
        second = json.loads(self.worker.reply(json.dumps(
            ['tail', 'demo', 'hp-control.csv', first['offset'], 900]).encode()))

        self.assertEqual(len(first['data']), 500)
        self.assertEqual(first['offset'], 500)
        self.assertEqual(second['data'], 'x' * 200)
        self.assertEqual(second['offset'], 700)

    def test_tail_rejects_unlisted_files(self):
        with self.assertRaises(ValueError):
            self.worker.reply(json.dumps(
                ['tail', 'demo', '../run.log', 0, 100]).encode())

    def test_start_live_is_opt_in(self):
        calls = []
        self.worker.start = lambda *args, live=False: calls.append(live) or {}

        self.worker.reply(json.dumps(['start', 'job', 131, 0]).encode())
        self.worker.reply(json.dumps(['start_live', 'job', 131, 0]).encode())

        self.assertEqual(calls, [False, True])

    def test_latest_skips_large_backlog_and_incomplete_record(self):
        f=self.worker.folder/'hp-series.csv'
        self.assertEqual(latest_csv(f,{1,2}),'')
        f.write_bytes(b'time_s,id,received_bytes\n'+b'0.1,1,500\n'*20000+
                      b'9.98,1,999\n9.98,2,998\n9.99,1,1000\n9.99,2,1')
        self.assertEqual(latest_csv(f,{1,2}),
                         'time_s,id,received_bytes\n9.99,1,1000\n9.98,2,998\n')
        with f.open('ab') as w:
            w.write(b'000\n')
        self.assertIn('9.99,2,1000',latest_csv(f,{1,2}))

    def test_latest_snapshot_aggregates_int_over_last_window(self):
        p=self.worker.folder/'hp-control.csv'
        header=('time_s,id,acked,window_bytes,rate_Bps,utilization,q1_cells,'
                'q2_cells,cap1_Bps,cap2_Bps,u1,u2,retransmissions\n')
        rows=''.join('%.1f,1,%d,1000,2000,0.5,%d,%d,1,2,0.1,0.2,0\n'%(
            i*.1,i,q,q//2) for i,q in enumerate((10,20,30,40,50)))
        p.write_text(header+rows+'bad,row\n')
        data,stats=latest_snapshot(p,{1})
        self.assertEqual(data,header+rows.splitlines(True)[-1])
        self.assertEqual(stats[1]['q1_cells'],dict(min=30,avg=40.,max=50,n=3))
        self.assertEqual(stats[1]['q2_cells'],dict(min=15,avg=20.,max=25,n=3))
        self.assertEqual(latest_snapshot(self.worker.folder/'missing.csv',{1}),('',{}))

    def test_live_query_is_job_bound_and_read_only(self):
        self.worker.live=True
        query=json.dumps(['latest','demo']).encode()
        p=self.worker.folder/'hp-control.csv'
        p.write_bytes(b'time_s,id,acked\n0.1,1,77\n0.2,1,111\n')
        self.assertEqual(json.loads(self.worker.reply(query))['data'],'time_s,id,acked\n0.2,1,111\n')
        with self.assertRaises(ValueError):
            self.worker.reply(b'["latest","another"]')
        self.worker.live=False
        with self.assertRaises(ValueError):
            self.worker.reply(query)
        self.assertEqual(p.stat().st_size, len(b'time_s,id,acked\n0.1,1,77\n0.2,1,111\n'))


if __name__ == '__main__':
    unittest.main()
