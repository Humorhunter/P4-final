import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import topology
import host_traffic
import switch_topology


class TopologyTests(unittest.TestCase):
    def setUp(self):
        self.cfg=topology.load_config()

    def test_all_pairs_and_distinct_receiver_ports(self):
        plan=topology.make_plan(self.cfg,'all-to-all',parallel=2)
        self.assertEqual({(f['src'],f['dst']) for f in plan['flows']},
                         {(s,d) for s in self.cfg['hosts'] for d in self.cfg['hosts'] if s!=d})
        self.assertEqual(len({(f['dst'],f['port']) for f in plan['flows']}),6)
        for f in plan['flows']:
            cmd=host_traffic.client_command(plan,f,'cubic')
            self.assertIn(self.cfg['hosts'][f['dst']]['ip'],cmd)
            self.assertNotIn('192.168.104.', ' '.join(cmd))

    def test_hotspots_are_ordered_nonoverlapping(self):
        flows=topology.make_plan(self.cfg,'hotspot',seconds=10)['flows']
        self.assertEqual([(f['dst'],f['start_offset_seconds']) for f in flows],
                         [('h3',0),('h3',0),('h2',13),('h2',13),('h1',26),('h1',26)])

    def test_incast_uses_byte_limit_and_records_streams(self):
        plan=topology.make_plan(self.cfg,'incast',parallel=8,burst_bytes=65536)
        self.assertEqual(len(plan['flows']),2)
        for f in plan['flows']:
            self.assertEqual(f['bytes_per_stream'],65536)
            self.assertEqual(f['parallel'],8)
            with self.assertRaisesRegex(ValueError, 'burst_traffic.py'):
                host_traffic.client_command(plan,f,'cubic')

    def test_host_adds_only_missing_experiment_entries(self):
        links=[{'address':self.cfg['hosts']['h1']['mac'],'flags':['UP'],'addr_info':[{'local':'192.168.104.7','prefixlen':24}]}]
        routes=[{'dst':'default','gateway':'192.168.104.1','dev':'eth0'}]
        with patch.object(topology,'run_json',side_effect=[links,routes]),patch.object(topology.subprocess,'run') as mutate:
            cmds=topology.prepare_host(self.cfg,'h1')
            mutate.assert_not_called()
        self.assertEqual(len(cmds),3)
        self.assertNotIn('default',str(cmds));self.assertNotIn('replace',str(cmds));self.assertNotIn('del',str(cmds))

    def test_conflicting_route_rejected_before_any_mutation(self):
        links=[{'address':self.cfg['hosts']['h1']['mac'],'flags':['UP'],'addr_info':[]}]
        routes=[{'dst':'192.168.3.0/24','gateway':'192.168.104.1','dev':'eth0'}]
        with patch.object(topology,'run_json',side_effect=[links,routes]),patch.object(topology.subprocess,'run') as mutate:
            with self.assertRaises(ValueError):topology.prepare_host(self.cfg,'h1',apply=True)
            mutate.assert_not_called()

    def test_data_checksums(self):
        topology.verify_data()

    def test_missed_start_is_not_reported_as_success(self):
        plan=topology.make_plan(self.cfg,'fanin')
        with tempfile.TemporaryDirectory() as tmp,patch.object(host_traffic.subprocess,'Popen') as popen:
            r=host_traffic.run_flow(plan,plan['flows'][0],'cubic',time.time()-10,Path(tmp),5)
            self.assertEqual(r['status'],'late_start');popen.assert_not_called()
            saved=json.loads(next(Path(tmp).glob('*.meta.json')).read_text())
            self.assertEqual(saved['status'],'late_start')

    def test_real_subprocess_json_error_is_failure_even_with_zero_exit(self):
        plan=topology.make_plan(self.cfg,'fanin')
        command=[sys.executable,'-c','import json; print(json.dumps({"error":"server busy"}))']
        with tempfile.TemporaryDirectory() as tmp,patch.object(host_traffic,'client_command',return_value=command):
            r=host_traffic.run_flow(plan,plan['flows'][0],'cubic',time.time(),Path(tmp),2)
            self.assertEqual(r['returncode'],0)
            self.assertEqual(r['status'],'failed')
            self.assertEqual(r['iperf_error'],'server busy')

    def test_zero_received_bytes_is_not_success(self):
        plan=topology.make_plan(self.cfg,'fanin')
        command=[sys.executable,'-c','import json; print(json.dumps({"end":{"sum_received":{"bytes":0}}}))']
        with tempfile.TemporaryDirectory() as tmp,patch.object(host_traffic,'client_command',return_value=command):
            r=host_traffic.run_flow(plan,plan['flows'][0],'cubic',time.time(),Path(tmp),2)
            self.assertEqual(r['status'],'failed')

    def test_real_subprocess_timeout_is_reaped_and_saved(self):
        plan=topology.make_plan(self.cfg,'incast')
        command=[sys.executable,'-c','import time; time.sleep(30)']
        with tempfile.TemporaryDirectory() as tmp,patch.object(host_traffic,'client_command',return_value=command):
            r=host_traffic.run_flow(plan,plan['flows'][0],'cubic',time.time(),Path(tmp),0.1)
            self.assertEqual(r['status'],'timeout')
            self.assertIsNotNone(r['returncode'])
            self.assertLess(r['elapsed_process_seconds'],5)


class ShapingTests(unittest.TestCase):
    def setUp(self):
        self.cfg=topology.load_config()
        self.gc=SimpleNamespace(Target=lambda **kw: SimpleNamespace(**kw))
        self.state={h['dev_port']:{'shape':{'max_rate':10003999,'max_burst_size':9216,'provisioning':'UPPER','unit':'BPS'},
                                        'sched':{'max_rate_enable':False}} for h in self.cfg['hosts'].values()}
        self.initial=copy.deepcopy(self.state)
        self.failed=False

    def read(self,gc,table,target,port):return copy.deepcopy(self.state[port][table])

    def write(self,gc,table,target,port,values):self.state[port][table].update(values)

    def test_partial_failure_rolls_back_all_ports(self):
        def failing_write(gc,table,target,port,values):
            if port==133 and values=={'max_rate_enable':True} and not self.failed:
                self.failed=True
                raise RuntimeError('injected hardware failure')
            self.write(gc,table,target,port,values)
        with tempfile.TemporaryDirectory() as tmp,patch.object(switch_topology,'tables',return_value=('shape','sched')),patch.object(switch_topology,'read_entry',side_effect=self.read),patch.object(switch_topology,'write_entry',side_effect=failing_write):
            with self.assertRaisesRegex(RuntimeError,'injected'):
                switch_topology.apply_profile(self.gc,None,self.cfg,'symmetric-2g',str(Path(tmp)/'backup.json'))
            self.assertTrue((Path(tmp)/'backup.json').exists())
            self.assertEqual(self.state,self.initial)

    def test_apply_and_restore_original_settings(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(switch_topology,'tables',return_value=('shape','sched')),patch.object(switch_topology,'read_entry',side_effect=self.read),patch.object(switch_topology,'write_entry',side_effect=self.write):
            path=Path(tmp)/'backup.json'
            result=switch_topology.apply_profile(self.gc,None,self.cfg,'asymmetric',str(path))
            self.assertEqual([r['shape']['max_rate'] for r in result['ports']],[1000000,1500000,2000000])
            switch_topology.restore(self.gc,None,self.cfg,json.loads(path.read_text()))
            self.assertEqual(self.state,self.initial)
            with self.assertRaises(FileExistsError):
                switch_topology.apply_profile(self.gc,None,self.cfg,'asymmetric',str(path))
            self.assertEqual(self.state,self.initial)

    def test_unknown_rate_unit_fails_without_writes(self):
        del self.state[132]['shape']['unit']
        with tempfile.TemporaryDirectory() as tmp,patch.object(switch_topology,'tables',return_value=('shape','sched')),patch.object(switch_topology,'read_entry',side_effect=self.read),patch.object(switch_topology,'write_entry') as mutate:
            with self.assertRaisesRegex(RuntimeError,'unit=BPS'):
                switch_topology.apply_profile(self.gc,None,self.cfg,'symmetric-2g',str(Path(tmp)/'backup.json'))
            mutate.assert_not_called();self.assertFalse((Path(tmp)/'backup.json').exists())

    def test_foreign_snapshot_rejected(self):
        with patch.object(switch_topology,'tables',return_value=('shape','sched')),patch.object(switch_topology,'read_entry',side_effect=self.read),patch.object(switch_topology,'write_entry') as mutate:
            saved=switch_topology.snapshot(self.gc,None,self.cfg);saved['ports'][0]['dev_port']=999
            with self.assertRaises(ValueError):switch_topology.restore(self.gc,None,self.cfg,saved)
            mutate.assert_not_called()


if __name__=='__main__':unittest.main()
