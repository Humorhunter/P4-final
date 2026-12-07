# HPCC/INT v1 wire format

This is the project-specific, single-switch HPCC baseline over UDP/IPv4. It
implements the telemetry and host transport needed by this experiment; it is
not a claim of interoperability with the full INT, RDMA, or HPCC NIC standards.

## Packet layout

All multibyte values use network byte order. The reserved UDP service port is
50000: DATA has destination port 50000, and ACK has source port 50000. The
receiver's ACK destination is the sender's UDP source port.

| Offset from UDP payload | Size | Field | Meaning |
| ---: | ---: | --- | --- |
| 0 | 4 | `magic` | ASCII `HPCC` (`0x48504343`) |
| 4 | 1 | `version` | `1` |
| 5 | 1 | `packet_type` | `1` DATA, `2` ACK |
| 6 | 2 | `flags` | Reserved; send as zero |
| 8 | 8 | `flow_id` | Opaque per-flow identifier |
| 16 | 8 | `seq_no` | DATA byte offset; ACK echoes the DATA sequence |
| 24 | 8 | `ack_no` | Cumulative next expected byte offset |
| 32 | 2 | `data_len` | Valid application bytes in this DATA segment; zero in ACK |
| 34 | 2 | `reserved` | Zero |
| 36 | 40 | `INT` | Fixed single-hop telemetry slot |
| 76 | 1200 | DATA payload | Fixed wire payload, padded with zeroes in the final segment |

The 36-byte HPCC header and 40-byte INT record are present in every DATA and
ACK. ACKs echo the DATA telemetry record unchanged. Only DATA is modified by
the switch. The maximum IPv4 datagram is 1304 bytes (20-byte IPv4 header,
8-byte UDP header, 76-byte protocol headers, and 1200-byte payload), below a
1500-byte MTU. IPv4 options and fragmentation are outside this baseline.

## INT slot

| Size | Field | Unit and source |
| ---: | --- | --- |
| 2 | `switch_id` | Stable local ID; initially `1` |
| 2 | `egress_port` | Tofino dev-port number |
| 2 | `queue_id` | Tofino egress queue ID |
| 2 | `flags` | Bit 0 means the record is valid |
| 4 | `queue_cells` | Raw `enq_qdepth`; each cell is 80 bytes |
| 8 | `tx_bytes` | Per-egress-port byte counter, zero-extended from a 32-bit counter |
| 8 | `timestamp_ns` | Egress global timestamp, in ns, widened from its 48-bit counter |
| 8 | `capacity_bytes_per_sec` | Egress capacity in bytes/s, not bits/s |
| 2 | `checksum_compensation` | One's-complement compensation for the remaining INT words |
| 2 | `reserved` | Zero |

The host converts `queue_cells` to bytes by multiplying by 80. The timestamp
wraps modulo 2^48 and must be unwrapped by the sender. The Tofino 1 Stateful
ALU only supports 32-bit counter increments here, so `tx_bytes` wraps modulo
2^32; compute its delta modulo 2^32 and sample often enough that less than
2^32 bytes can pass between samples (about 3.4 seconds at 10 Gbit/s). Counter
differences are matched by switch, egress port, and queue; unrelated egress
samples must not be mixed. `tx_bytes` is a port-wide counter so HPCC observes
the aggregate load sharing that output. The capacity table defaults to the
unshaped 10 Gbit/s port rate (1,250,000,000 bytes/s); a shaped experiment must
set the table to the effective shaper rate divided by eight before sending.

The switch sets `checksum_compensation` so the INT slot's one's-complement sum
is neutral. It can therefore update telemetry without changing the IPv4 UDP
checksum. The receiver validates the normal UDP checksum, then echoes the INT
record in ACK. ACK telemetry is not appended or rewritten by the switch.

## Transport semantics

- DATA sequence numbers and ACK numbers are byte offsets within one flow.
- ACK `ack_no` is cumulative: all bytes below it have been received in order.
- The receiver ACKs each DATA; duplicate/out-of-order DATA must not advance the
  cumulative ACK past a gap.
- `data_len` carries valid application bytes. Padding is not delivered or
  counted as application data.
- The baseline uses one telemetry record per DATA (`N=1`) and does not
  implement multi-hop record selection.
- `capacity_bytes_per_sec` is used with `queue_bytes` and byte-counter
  differences; the sender must keep the units consistent when calculating
  utilization.

## Host reference implementation

`hpcc/host/hpcc_host.py` is a standard-library-only sender and receiver for this
wire format. The sender transmits fixed 1200-byte DATA payloads (zero-padded in
the final segment), tracks cumulative ACKs, buffers out-of-order segments at
the receiver, retries the oldest outstanding segment on timeout, and verifies
received bytes against a deterministic per-flow pattern. Each ACK echoes the
DATA INT slot, which the sender uses for single-hop feedback. The operating
system validates the UDP checksum; the P4 INT compensation keeps that checksum
unchanged when telemetry is inserted.

The sender starts with `Winit = (NIC_bps / 8) * base_RTT`, paces at `W / T`,
and uses the peak per-ACK utilization within each RTT epoch. For an epoch with
`U > eta`, it sets `W = max(WAI, Wref * max(2^-maxStage, eta/U))`; otherwise
it sets `W = Wref + WAI`. Defaults are `eta=0.95`, `maxStage=5`, and
`WAI=1200` bytes (one DATA payload); tune `--wai-bytes` for the expected
concurrent-flow count. `--base-rtt-us` should be set from an idle-path RTT
measurement; the default 250 us is a starting point, not a measured invariant.
The telemetry estimator samples each `(switch_id, egress_port, queue_id)`
independently and rejects out-of-order timestamps or gaps above one second.

Example on H3, expecting one 1 MiB flow:

```sh
python3 hpcc/host/hpcc_host.py receive --bind 0.0.0.0 --bytes 1048576 --flows 1
```

Then on H1:

```sh
python3 hpcc/host/hpcc_host.py send 192.168.3.2 --bind 192.168.1.2 \
  --bytes 1048576 --base-rtt-us 250 --wai-bytes 1200
```

For concurrent flows, start a receiver with `--flows N` and start N sender
processes with distinct flow IDs (or let each sender generate one). The receiver
exits only after all expected flows complete. Port 50000 must be available.

The focused host tests run with:

```sh
python3 -m unittest discover -s hpcc/host -p 'test_*.py' -v
```

A loopback test covers host transport and payload verification only; it does
not validate switch loading, INT field values, hardware checksums, or live
congestion response. Do not treat it as an end-to-end hardware result.
