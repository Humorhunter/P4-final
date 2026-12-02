import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import dctcp_host
import host_traffic


class DctcpHostTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / 'tcp_ecn').write_text('1')
        (self.root / 'tcp_available_congestion_control').write_text('reno cubic dctcp\n')

    def tearDown(self):
        self.tmp.cleanup()

    def test_check_accepts_enabled_ecn_and_available_dctcp(self):
        self.assertEqual(dctcp_host.check_dctcp_ecn(self.root),
                         {'tcp_ecn': '1', 'dctcp_available': True})

    def test_check_rejects_disabled_ecn(self):
        (self.root / 'tcp_ecn').write_text('0')
        with self.assertRaisesRegex(RuntimeError, 'Outgoing ECN is disabled'):
            dctcp_host.check_dctcp_ecn(self.root)

    def test_check_rejects_incoming_only_ecn(self):
        (self.root / 'tcp_ecn').write_text('2')
        with self.assertRaisesRegex(RuntimeError, 'only enables incoming ECN'):
            dctcp_host.check_dctcp_ecn(self.root)

    def test_check_rejects_missing_dctcp_algorithm(self):
        (self.root / 'tcp_available_congestion_control').write_text('reno cubic\n')
        with self.assertRaisesRegex(RuntimeError, 'DCTCP is unavailable'):
            dctcp_host.check_dctcp_ecn(self.root)

    def test_enable_ecn_changes_only_the_ecn_sysctl(self):
        (self.root / 'tcp_ecn').write_text('2')
        result = dctcp_host.enable_ecn(self.root)
        self.assertEqual(result['tcp_ecn'], '1')
        self.assertEqual((self.root / 'tcp_available_congestion_control').read_text(), 'reno cubic dctcp\n')

    def test_host_traffic_refuses_unready_dctcp_before_creating_output(self):
        output = self.root / 'output'
        argv = ['host_traffic.py', 'run', '--plan', 'unused.json', '--host', 'h1',
                '--out', str(output), '--algorithm', 'dctcp', '--start-at', '9999999999']
        with patch.object(host_traffic.shutil, 'which', return_value='/usr/bin/iperf3'), \
                patch.object(host_traffic.dctcp_host, 'check_dctcp_ecn',
                             side_effect=RuntimeError('outgoing ECN unavailable')), \
                patch.object(sys, 'argv', argv):
            with self.assertRaises(SystemExit) as error:
                host_traffic.main()
        self.assertEqual(error.exception.code, 2)
        self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
