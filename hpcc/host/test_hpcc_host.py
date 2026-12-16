import socket
import struct
import threading
import time
import unittest

from hpcc_host import (
    ACK,
    DATA,
    HEADER_SIZE,
    INT_SIZE,
    INT_SLOT,
    PAYLOAD_SIZE,
    HPCCWindow,
    Telemetry,
    TelemetryEstimator,
    decode_packet,
    encode_packet,
    make_payload,
    receive_flows,
    send_flow,
    zero_telemetry,
)


class ProtocolTests(unittest.TestCase):
    def test_fixed_wire_layout_and_zero_padded_payload(self):
        payload = make_payload(7, 0, 3)
        raw = encode_packet(DATA, 7, 0, 0, 3, zero_telemetry(), payload)
        packet = decode_packet(raw)
        self.assertEqual((HEADER_SIZE, INT_SIZE), (36, 40))
        self.assertEqual(len(raw), HEADER_SIZE + INT_SIZE + PAYLOAD_SIZE)
        self.assertEqual(packet.data_len, 3)
        self.assertEqual(packet.payload[:3], bytes((7, 8, 9)))
        self.assertEqual(packet.payload[3:], bytes(PAYLOAD_SIZE - 3))

    def test_ack_must_not_contain_application_data(self):
        raw = encode_packet(ACK, 7, 0, 0, 0, zero_telemetry(), b"x")
        with self.assertRaisesRegex(ValueError, "ACK"):
            decode_packet(raw)

    def test_valid_int_requires_neutral_checksum_compensation(self):
        bad_int = INT_SLOT.pack(1, 132, 0, 1, 0, 0, 0, 0, 0, 0)
        raw = encode_packet(DATA, 7, 0, 0, 1, bad_int,
                            make_payload(7, 0, 1))
        with self.assertRaisesRegex(ValueError, "checksum"):
            decode_packet(raw)

    def test_neutral_int_checksum_is_accepted(self):
        fields = [1, 132, 0, 1, 0, 0, 0, 0, 0, 0]
        total = sum(struct.unpack("!20H", INT_SLOT.pack(*fields)))
        while total >> 16:
            total = (total & 0xFFFF) + (total >> 16)
        fields[-2] = (~total) & 0xFFFF
        telemetry = INT_SLOT.pack(*fields)
        packet = decode_packet(encode_packet(
            DATA, 7, 0, 0, 1, telemetry, make_payload(7, 0, 1)))
        self.assertTrue(packet.telemetry.valid)

    def test_telemetry_counter_wrap_is_unwrapped(self):
        estimator = TelemetryEstimator(250e-6)
        before = Telemetry(1, 132, 0, 1, 0, (1 << 32) - 10,
                           (1 << 48) - 20, 1_000_000_000, 0, 0)
        after = Telemetry(1, 132, 0, 1, 0, 20, 80,
                          1_000_000_000, 0, 0)
        self.assertIsNone(estimator.observe(before))
        self.assertAlmostEqual(estimator.observe(after), 0.3)

    def test_out_of_order_telemetry_does_not_replace_baseline(self):
        estimator = TelemetryEstimator(250e-6)
        first = Telemetry(1, 132, 0, 1, 0, 100, 100, 1_000_000_000, 0, 0)
        older = Telemetry(1, 132, 0, 1, 0, 900, 90, 1_000_000_000, 0, 0)
        newest = Telemetry(1, 132, 0, 1, 0, 110, 110, 1_000_000_000, 0, 0)
        self.assertIsNone(estimator.observe(first))
        self.assertIsNone(estimator.observe(older))
        self.assertAlmostEqual(estimator.observe(newest), 1.0)

    def test_ack_epoch_fast_reaction_and_idle_do_not_grow_reference(self):
        controller = HPCCWindow(8_000_000, 0.001, now=0.0)
        controller.observe(2.0, ack_no=1200, next_seq=4800)
        self.assertAlmostEqual(controller.window, 555.0)
        reference = controller.reference_window
        controller.observe(3.0, ack_no=2400, next_seq=4800)
        self.assertLess(controller.window, reference)
        self.assertEqual(controller.reference_window, reference)
        window = controller.window
        controller.tick(1000)
        self.assertEqual(controller.window, window)
        controller.observe(0.1, ack_no=6000, next_seq=7200)
        self.assertEqual(controller.last_update_seq, 7200)
        self.assertLessEqual(controller.pacing_rate, 1_000_000)


class LoopbackTests(unittest.TestCase):
    @staticmethod
    def free_port():
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        return port

    def test_reliable_udp_flow_completes_and_verifies_payload(self):
        port = self.free_port()
        failures = []

        def run_receiver():
            try:
                receive_flows("127.0.0.1", port, 5003, 1, timeout_seconds=3)
            except Exception as exc:
                failures.append(exc)

        thread = threading.Thread(target=run_receiver, daemon=True)
        thread.start()
        time.sleep(0.05)
        stats = send_flow("127.0.0.1", 5003, port=port,
                          bind="127.0.0.1", flow_id=1234,
                          nic_bps=8_000_000, base_rtt_us=1000)
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive(), "receiver did not complete")
        self.assertEqual(failures, [])
        self.assertEqual(stats.byte_count, 5003)
        self.assertEqual(stats.retransmissions, 0)

    def test_receiver_buffers_out_of_order_data_until_gap_fills(self):
        port = self.free_port()
        failures = []

        def run_receiver():
            try:
                receive_flows("127.0.0.1", port, 2400, 1, timeout_seconds=3)
            except Exception as exc:
                failures.append(exc)

        thread = threading.Thread(target=run_receiver, daemon=True)
        thread.start()
        time.sleep(0.05)
        sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sender.bind(("127.0.0.1", 0))
        sender.settimeout(2)
        try:
            sender.sendto(encode_packet(DATA, 88, 1200, 0, 1200,
                                        zero_telemetry(), make_payload(88, 1200, 1200)),
                          ("127.0.0.1", port))
            first_ack = decode_packet(sender.recvfrom(2048)[0])
            self.assertEqual(first_ack.ack_no, 0)
            sender.sendto(encode_packet(DATA, 88, 0, 0, 1200,
                                        zero_telemetry(), make_payload(88, 0, 1200)),
                          ("127.0.0.1", port))
            second_ack = decode_packet(sender.recvfrom(2048)[0])
            self.assertEqual(second_ack.ack_no, 2400)
        finally:
            sender.close()
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive(), "receiver did not complete")
        self.assertEqual(failures, [])

    def test_receiver_replies_to_duplicate_after_completion(self):
        port = self.free_port()
        done = []
        thread = threading.Thread(target=lambda: done.append(receive_flows(
            "127.0.0.1", port, 100, 1, timeout_seconds=3, linger_seconds=0.3)), daemon=True)
        thread.start()
        time.sleep(0.05)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            sender.settimeout(1)
            data = encode_packet(DATA, 90, 0, 0, 100, zero_telemetry(), make_payload(90, 0, 100))
            sender.sendto(data, ("127.0.0.1", port))
            sender.recvfrom(2048)  # 模拟应用未收到首次完成 ACK。
            time.sleep(0.1)
            sender.sendto(data, ("127.0.0.1", port))
            self.assertEqual(decode_packet(sender.recvfrom(2048)[0]).ack_no, 100)
        thread.join(2)
        self.assertEqual(len(done), 1)

    def test_sender_retransmits_after_dropped_first_packet(self):
        port = self.free_port()
        failures = []
        ready = threading.Event()

        def drop_first_then_ack():
            server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            server.bind(("127.0.0.1", port))
            ready.set()
            server.settimeout(3)
            try:
                dropped = False
                while True:
                    raw, peer = server.recvfrom(2048)
                    packet = decode_packet(raw)
                    if not dropped:
                        dropped = True
                        continue
                    ack = encode_packet(ACK, packet.flow_id, packet.seq_no,
                                        packet.seq_no + packet.data_len, 0,
                                        packet.telemetry_raw)
                    server.sendto(ack, peer)
                    return
            except Exception as exc:
                failures.append(exc)
            finally:
                server.close()

        thread = threading.Thread(target=drop_first_then_ack, daemon=True)
        thread.start()
        self.assertTrue(ready.wait(2), "test peer did not bind its UDP port")
        stats = send_flow("127.0.0.1", 100, port=port,
                          bind="127.0.0.1", flow_id=4321,
                          nic_bps=8_000_000, base_rtt_us=1000)
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive(), "test peer did not complete")
        self.assertEqual(failures, [])
        self.assertEqual(stats.byte_count, 100)
        self.assertEqual(stats.retransmissions, 1)


if __name__ == "__main__":
    unittest.main()
