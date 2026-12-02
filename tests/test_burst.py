import concurrent.futures
import hashlib
import socket
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import burst_traffic as burst


class BurstTests(unittest.TestCase):
    def exchange(self, size, data, digest):
        left, right = socket.socketpair()
        flow = {'flow_id':'test','parallel':1,'bytes_per_stream':size}
        with concurrent.futures.ThreadPoolExecutor() as pool:
            result = pool.submit(burst.receive, right, ('127.0.0.1',1), flow)
            with left:
                left.sendall(burst.HEADER.pack(0,size,digest)+data)
                left.shutdown(socket.SHUT_WR)
                reply = left.recv(burst.HEADER.size)
            return result.result(timeout=2),reply

    def test_ack_only_after_exact_bytes_and_digest(self):
        data=bytes(262144);digest=hashlib.sha256(data).digest()
        result, reply=self.exchange(len(data),data,digest)
        self.assertEqual(result['status'],'ok')
        self.assertEqual(result['received_bytes'],len(data))
        self.assertEqual(burst.HEADER.unpack(reply),(0,len(data),digest))

    def test_truncated_stream_not_success(self):
        result,reply=self.exchange(20,b'short',hashlib.sha256(b'short').digest())
        self.assertEqual(result['status'],'failed');self.assertEqual(reply,b'')

    def test_corrupt_payload_not_acknowledged(self):
        result,reply=self.exchange(4,b'abcd',hashlib.sha256(b'bad!').digest())
        self.assertEqual(result['status'],'failed');self.assertEqual(reply,b'')
