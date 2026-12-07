#!/usr/bin/env python3
"""Minimal reliable UDP transport with single-hop HPCC/INT feedback."""

from __future__ import annotations

import argparse
import hashlib
import secrets
import select
import socket
import struct
import sys
import time
from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple

MAGIC = 0x48504343
VERSION = 1
DATA = 1
ACK = 2
UDP_PORT = 50000
PAYLOAD_SIZE = 1200
HEADER = struct.Struct("!IBBHQQQHH")
INT_SLOT = struct.Struct("!HHHHIQQQHH")
HEADER_SIZE = HEADER.size
INT_SIZE = INT_SLOT.size
PREFIX_SIZE = HEADER_SIZE + INT_SIZE
TX_MASK = (1 << 32) - 1
TIME_MASK = (1 << 48) - 1
TIME_HALF = 1 << 47
MAX_SAMPLE_GAP_NS = 1_000_000_000


@dataclass(frozen=True)
class Telemetry:
    switch_id: int
    egress_port: int
    queue_id: int
    flags: int
    queue_cells: int
    tx_bytes: int
    timestamp_ns: int
    capacity_bytes_per_sec: int
    checksum_compensation: int
    reserved: int

    @property
    def valid(self) -> bool:
        return bool(self.flags & 1)


@dataclass(frozen=True)
class Packet:
    packet_type: int
    flow_id: int
    seq_no: int
    ack_no: int
    data_len: int
    telemetry: Telemetry
    telemetry_raw: bytes
    payload: bytes


def int_checksum_valid(raw: bytes) -> bool:
    if len(raw) != INT_SIZE:
        return False
    total = sum(struct.unpack("!20H", raw))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return total == 0xFFFF


def encode_packet(packet_type: int, flow_id: int, seq_no: int, ack_no: int,
                  data_len: int, telemetry_raw: bytes, payload: bytes = b"") -> bytes:
    if len(telemetry_raw) != INT_SIZE:
        raise ValueError("INT slot must be exactly 40 bytes")
    header = HEADER.pack(MAGIC, VERSION, packet_type, 0, flow_id, seq_no,
                         ack_no, data_len, 0)
    return header + telemetry_raw + payload


def decode_packet(raw: bytes) -> Packet:
    if len(raw) < PREFIX_SIZE:
        raise ValueError("datagram is shorter than protocol headers")
    magic, version, packet_type, flags, flow_id, seq_no, ack_no, data_len, reserved = HEADER.unpack_from(raw)
    if magic != MAGIC or version != VERSION:
        raise ValueError("unsupported HPCC magic or version")
    if packet_type not in (DATA, ACK) or flags != 0 or reserved != 0 or flow_id == 0:
        raise ValueError("invalid HPCC header fields")
    telemetry_raw = raw[HEADER_SIZE:PREFIX_SIZE]
    telemetry = Telemetry(*INT_SLOT.unpack(telemetry_raw))
    if telemetry.reserved != 0 or telemetry.flags & ~1:
        raise ValueError("invalid INT flags or reserved field")
    if telemetry.valid and not int_checksum_valid(telemetry_raw):
        raise ValueError("INT checksum compensation is invalid")
    payload = raw[PREFIX_SIZE:]
    if packet_type == DATA:
        if data_len < 1 or data_len > PAYLOAD_SIZE or len(payload) != PAYLOAD_SIZE:
            raise ValueError("invalid DATA payload size")
    elif data_len != 0 or payload:
        raise ValueError("ACK must not contain application data")
    return Packet(packet_type, flow_id, seq_no, ack_no, data_len,
                  telemetry, telemetry_raw, payload)


def zero_telemetry() -> bytes:
    return INT_SLOT.pack(0, 0, 0, 0, 0, 0, 0, 0, 0, 0)


def make_payload(flow_id: int, seq_no: int, data_len: int) -> bytes:
    body = bytes((flow_id + seq_no + offset) & 0xFF for offset in range(data_len))
    return body.ljust(PAYLOAD_SIZE, b"\0")


def payload_is_valid(flow_id: int, seq_no: int, data_len: int, payload: bytes) -> bool:
    return payload == make_payload(flow_id, seq_no, data_len)


class TelemetryEstimator:
    """Estimate utilization from successive samples of the same egress queue."""

    def __init__(self, base_rtt_seconds: float):
        self.base_rtt_seconds = base_rtt_seconds
        self.previous: Dict[Tuple[int, int, int], Telemetry] = {}

    def observe(self, sample: Telemetry) -> Optional[float]:
        if not sample.valid or sample.capacity_bytes_per_sec <= 0:
            return None
        key = (sample.switch_id, sample.egress_port, sample.queue_id)
        previous = self.previous.get(key)
        if previous is None:
            self.previous[key] = sample
            return None
        elapsed_ns = (sample.timestamp_ns - previous.timestamp_ns) & TIME_MASK
        if elapsed_ns >= TIME_HALF:
            return None
        self.previous[key] = sample
        if elapsed_ns == 0 or elapsed_ns > MAX_SAMPLE_GAP_NS:
            return None
        byte_delta = (sample.tx_bytes - previous.tx_bytes) & TX_MASK
        tx_rate = byte_delta * 1_000_000_000 / elapsed_ns
        queue_bytes = sample.queue_cells * 80
        utilization = (queue_bytes /
                       (sample.capacity_bytes_per_sec * self.base_rtt_seconds)
                       + tx_rate / sample.capacity_bytes_per_sec)
        return max(0.0, utilization)


class HPCCWindow:
    """RTT-epoch HPCC window controller using per-ACK utilization samples."""

    def __init__(self, nic_bps: int, base_rtt_seconds: float,
                 eta: float = 0.95, wai_bytes: float = 80.0, max_stage: int = 5,
                 now: Optional[float] = None):
        if nic_bps <= 0 or base_rtt_seconds <= 0 or not 0 < eta < 1:
            raise ValueError("invalid HPCC controller parameters")
        if wai_bytes <= 0 or max_stage < 1:
            raise ValueError("WAI and max-stage must be positive")
        initial = nic_bps / 8 * base_rtt_seconds
        self.window = max(wai_bytes, initial)
        self.reference_window = self.window
        self.nic_bps = nic_bps
        self.rtt = base_rtt_seconds
        self.eta = eta
        self.wai = wai_bytes
        self.max_stage = max_stage
        self.round_started = time.monotonic() if now is None else now
        self.round_peak_utilization = 0.0

    def observe(self, utilization: float, now: Optional[float] = None) -> None:
        current = time.monotonic() if now is None else now
        self.tick(current)
        self.round_peak_utilization = max(self.round_peak_utilization, utilization)

    def tick(self, now: Optional[float] = None) -> None:
        current = time.monotonic() if now is None else now
        rounds = int((current - self.round_started) / self.rtt)
        for _ in range(max(0, rounds)):
            peak = self.round_peak_utilization
            if peak > self.eta:
                # Limit any one RTT's decrease to 2**max_stage while using the
                # worst per-ACK sample relative to the RTT reference window.
                factor = max(2.0 ** -self.max_stage, self.eta / peak)
                self.window = max(self.wai,
                                  min(self.window, self.reference_window * factor))
            else:
                self.window = self.reference_window + self.wai
            self.reference_window = self.window
            self.round_peak_utilization = 0.0
            self.round_started += self.rtt

    @property
    def pacing_rate(self) -> float:
        return max(1.0, self.window / self.rtt)


@dataclass
class PendingSegment:
    data_len: int
    sent_at: float
    retries: int = 0


@dataclass
class TransferStats:
    flow_id: int
    byte_count: int
    duration_seconds: float
    retransmissions: int


def send_flow(destination: str, byte_count: int, port: int = UDP_PORT,
              bind: str = "0.0.0.0", flow_id: Optional[int] = None,
              nic_bps: int = 10_000_000_000, base_rtt_us: float = 250.0,
              eta: float = 0.95, wai_bytes: float = 1200.0,
              max_stage: int = 5) -> TransferStats:
    if byte_count <= 0:
        raise ValueError("byte count must be positive")
    if not 1 <= port <= 65535 or base_rtt_us <= 0:
        raise ValueError("invalid UDP port or base RTT")
    flow_id = secrets.randbits(64) or 1 if flow_id is None else flow_id
    if not 1 <= flow_id < (1 << 64):
        raise ValueError("flow ID must fit a nonzero unsigned 64-bit value")
    base_rtt = base_rtt_us / 1_000_000
    destination_ip = socket.gethostbyname(destination)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((bind, 0))
    sock.setblocking(False)
    controller = HPCCWindow(nic_bps, base_rtt, eta, wai_bytes, max_stage)
    estimator = TelemetryEstimator(base_rtt)
    pending: Dict[int, PendingSegment] = {}
    next_seq = 0
    acked = 0
    next_send_at = time.monotonic()
    rto = 0.05
    srtt: Optional[float] = None
    rttvar: Optional[float] = None
    retransmissions = 0
    started = time.monotonic()

    try:
        while acked < byte_count:
            now = time.monotonic()
            controller.tick(now)
            if next_seq < byte_count:
                length = min(PAYLOAD_SIZE, byte_count - next_seq)
                window_open = next_seq == acked or next_seq + length <= acked + controller.window
                if window_open and now >= next_send_at:
                    payload = make_payload(flow_id, next_seq, length)
                    datagram = encode_packet(DATA, flow_id, next_seq, 0, length,
                                             zero_telemetry(), payload)
                    sock.sendto(datagram, (destination_ip, port))
                    pending[next_seq] = PendingSegment(length, now)
                    next_seq += length
                    next_send_at = max(now, next_send_at) + length / controller.pacing_rate
                    continue

            oldest_seq = next(iter(pending)) if pending else None
            timeout = 0.05
            if oldest_seq is not None:
                timeout = min(timeout, max(0.0, pending[oldest_seq].sent_at + rto - now))
            if next_seq < byte_count and (next_seq == acked or next_seq + min(PAYLOAD_SIZE, byte_count - next_seq) <= acked + controller.window):
                timeout = min(timeout, max(0.0, next_send_at - now))
            readable, _, _ = select.select([sock], [], [], timeout)
            if readable:
                raw, peer = sock.recvfrom(65535)
                try:
                    packet = decode_packet(raw)
                except ValueError as exc:
                    print(f"sender: ignored malformed datagram: {exc}", file=sys.stderr)
                    continue
                if peer[1] != port or packet.packet_type != ACK or packet.flow_id != flow_id:
                    continue
                utilization = estimator.observe(packet.telemetry)
                if utilization is not None:
                    controller.observe(utilization, time.monotonic())
                if (packet.ack_no > next_seq or packet.ack_no > byte_count
                        or packet.ack_no < acked
                        or (packet.ack_no != byte_count
                            and packet.ack_no % PAYLOAD_SIZE != 0)):
                    continue
                if packet.ack_no > acked:
                    acked = packet.ack_no
                    for seq in list(pending):
                        segment = pending[seq]
                        if seq + segment.data_len <= acked:
                            if segment.retries == 0:
                                sample_rtt = max(0.000001, time.monotonic() - segment.sent_at)
                                if srtt is None:
                                    srtt = sample_rtt
                                    rttvar = sample_rtt / 2
                                else:
                                    assert rttvar is not None
                                    rttvar = 0.75 * rttvar + 0.25 * abs(srtt - sample_rtt)
                                    srtt = 0.875 * srtt + 0.125 * sample_rtt
                                rto = min(1.0, max(0.005, srtt + max(0.001, 4 * rttvar)))
                            del pending[seq]
            now = time.monotonic()
            if pending:
                oldest_seq = next(iter(pending))
                segment = pending[oldest_seq]
                if now - segment.sent_at >= rto:
                    if segment.retries >= 8:
                        raise TimeoutError(f"flow {flow_id} timed out at byte {oldest_seq}")
                    payload = make_payload(flow_id, oldest_seq, segment.data_len)
                    datagram = encode_packet(DATA, flow_id, oldest_seq, 0,
                                             segment.data_len, zero_telemetry(), payload)
                    sock.sendto(datagram, (destination_ip, port))
                    segment.sent_at = now
                    segment.retries += 1
                    retransmissions += 1
                    rto = min(1.0, rto * 2)
        return TransferStats(flow_id, acked, time.monotonic() - started, retransmissions)
    finally:
        sock.close()


@dataclass
class ReceiveFlow:
    source: Tuple[str, int]
    next_expected: int = 0
    buffered: Dict[int, bytes] = field(default_factory=dict)
    digest: object = field(default_factory=hashlib.sha256)


def receive_flows(bind: str, port: int, flow_bytes: int, expected_flows: int,
                  timeout_seconds: Optional[float] = None) -> Dict[int, str]:
    if not 1 <= port <= 65535 or flow_bytes <= 0 or expected_flows <= 0:
        raise ValueError("port, flow bytes, and expected flows must be positive")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((bind, port))
    sock.settimeout(timeout_seconds)
    flows: Dict[int, ReceiveFlow] = {}
    completed: Dict[int, str] = {}
    print(f"receiver listening on {bind}:{port}; expecting {expected_flows} flow(s)", flush=True)
    try:
        while len(completed) < expected_flows:
            raw, source = sock.recvfrom(65535)
            try:
                packet = decode_packet(raw)
            except ValueError as exc:
                print(f"receiver: ignored malformed datagram: {exc}", file=sys.stderr)
                continue
            if packet.packet_type != DATA:
                continue
            valid_segment = (
                packet.seq_no < flow_bytes
                and packet.seq_no % PAYLOAD_SIZE == 0
                and packet.data_len == min(PAYLOAD_SIZE, flow_bytes - packet.seq_no)
                and payload_is_valid(packet.flow_id, packet.seq_no,
                                     packet.data_len, packet.payload)
            )
            if not valid_segment:
                print(f"receiver: rejected invalid DATA flow={packet.flow_id} seq={packet.seq_no}", file=sys.stderr)
                continue
            state = flows.get(packet.flow_id)
            if state is None:
                if len(flows) >= expected_flows:
                    print(f"receiver: ignored unexpected flow {packet.flow_id}", file=sys.stderr)
                    continue
                state = ReceiveFlow(source)
                flows[packet.flow_id] = state
            if state.source != source:
                print(f"receiver: rejected changed source for flow {packet.flow_id}", file=sys.stderr)
                continue
            if packet.seq_no == state.next_expected:
                state.digest.update(packet.payload[:packet.data_len])
                state.next_expected += packet.data_len
                while state.next_expected in state.buffered:
                    chunk = state.buffered.pop(state.next_expected)
                    state.digest.update(chunk)
                    state.next_expected += len(chunk)
            elif packet.seq_no > state.next_expected:
                state.buffered.setdefault(packet.seq_no,
                                          packet.payload[:packet.data_len])
            ack = encode_packet(ACK, packet.flow_id, packet.seq_no,
                                state.next_expected, 0, packet.telemetry_raw)
            sock.sendto(ack, source)
            if state.next_expected == flow_bytes and packet.flow_id not in completed:
                digest = state.digest.hexdigest()
                completed[packet.flow_id] = digest
                print(f"receiver complete flow={packet.flow_id} bytes={flow_bytes} sha256={digest}", flush=True)
        return completed
    finally:
        sock.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    receiver = commands.add_parser("receive", help="receive and verify flows")
    receiver.add_argument("--bind", default="0.0.0.0")
    receiver.add_argument("--port", type=int, default=UDP_PORT)
    receiver.add_argument("--bytes", type=int, required=True, dest="flow_bytes")
    receiver.add_argument("--flows", type=int, default=1)
    receiver.add_argument("--timeout", type=float)
    sender = commands.add_parser("send", help="send one flow with HPCC pacing")
    sender.add_argument("destination")
    sender.add_argument("--bind", default="0.0.0.0")
    sender.add_argument("--port", type=int, default=UDP_PORT)
    sender.add_argument("--bytes", type=int, required=True, dest="byte_count")
    sender.add_argument("--flow-id", type=int)
    sender.add_argument("--nic-bps", type=int, default=10_000_000_000)
    sender.add_argument("--base-rtt-us", type=float, default=250.0)
    sender.add_argument("--eta", type=float, default=0.95)
    sender.add_argument("--wai-bytes", type=float, default=1200.0)
    sender.add_argument("--max-stage", type=int, default=5)
    args = parser.parse_args()
    try:
        if args.command == "receive":
            receive_flows(args.bind, args.port, args.flow_bytes,
                          args.flows, args.timeout)
        else:
            stats = send_flow(args.destination, args.byte_count, args.port,
                              args.bind, args.flow_id, args.nic_bps,
                              args.base_rtt_us, args.eta, args.wai_bytes,
                              args.max_stage)
            print(f"sender complete flow={stats.flow_id} bytes={stats.byte_count} "
                  f"duration={stats.duration_seconds:.6f}s "
                  f"retransmissions={stats.retransmissions}")
    except (OSError, TimeoutError, ValueError) as exc:
        print(f"hpcc_host: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
