import json
import sys
import tempfile
import unittest
from pathlib import Path

_saved_argv = sys.argv
sys.argv = ['agent.py', '1']
from agent import Worker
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


if __name__ == '__main__':
    unittest.main()
