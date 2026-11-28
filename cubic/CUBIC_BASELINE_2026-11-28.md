# CUBIC Baseline Run

Date: 2026-11-28
Switch: P4-104
SDE: 9.13.0
Pipeline: `simple_forward`

## Topology

| Port | Endpoint | Data-plane address | TCP congestion control |
| --- | --- | --- | --- |
| 9/0 | Sender 1 | `192.168.1.2/24` | `cubic` |
| 9/1 | Sender 2 | `192.168.2.2/24` | `cubic` |
| 9/2 | Receiver | `192.168.3.2/24` | `cubic` |

The existing `192.168.104.x/24` management addresses were retained. Static
routes to the other experiment subnets use the local gateway; no default route
was changed. The P4 controller enabled ports 9/0–9/2 and programmed the
three-subnet forwarding tables.

## Connectivity

Each endpoint reached the other two endpoints with 2/2 ICMP replies and 0%
packet loss. Direct ICMP echo to the gateway IPs did not receive replies; this
did not prevent gateway ARP handling or routed endpoint traffic.

## Single-flow results

The receiver ran `iperf3 -s -B 192.168.3.2`. Each sender ran a 10-second test
bound to its data-plane address:

```sh
iperf3 -c 192.168.3.2 -B <sender-data-plane-IP> -t 10 -i 1
```

| Flow | Receiver bitrate |
| --- | ---: |
| 9/0 (`192.168.1.2`) → 9/2 (`192.168.3.2`) | 9.25 Gbit/s |
| 9/1 (`192.168.2.2`) → 9/2 (`192.168.3.2`) | 9.26 Gbit/s |

## Repeated single-flow results

Each sender then ran five sequential 10-second tests to the same receiver.
Tests were run one sender at a time; the reported bitrate is the iperf3
sender-side summary. The shell loop used was:

```sh
for n in 1 2 3 4 5; do
  r=$(iperf3 -c 192.168.3.2 -B <sender-data-plane-IP> -t 10 -i 10 |
    awk '/sender$/ {print $7}')
  echo "RUN_$n $r"
done
```

| Flow | Run 1 | Run 2 | Run 3 | Run 4 | Run 5 | Mean ± sample SD | Range |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 9/0 → 9/2 | 9.29 | 9.40 | 9.41 | 9.38 | 9.38 | 9.37 ± 0.05 | 9.29–9.41 |
| 9/1 → 9/2 | 9.41 | 9.34 | 8.86 | 9.09 | 9.29 | 9.20 ± 0.22 | 8.86–9.41 |

Rates and summary statistics are in Gbit/s; the mean and sample standard
deviation are calculated from iperf3's displayed two-decimal rates. The
9/1 measurements varied more; host/platform load may affect these results,
so they are a repeatability check rather than a controlled comparison.

## Simultaneous two-sender result

Two 10-second clients ran concurrently to the receiver, using ports 5201 and
5202 to keep the server instances separate.

| Flow | Sender bitrate | Retransmits |
| --- | ---: | ---: |
| 9/0 → 9/2, port 5201 | 4.08 Gbit/s | 244 |
| 9/1 → 9/2, port 5202 | 5.38 Gbit/s | 277 |
| Aggregate | 9.46 Gbit/s | — |

The two temporary `iperf3` server processes were stopped after the test.

## Controlled 5 Gbit/s egress-shaper check

The shared receiver port 9/2 (`dev_port=134`) is a 10G port. The SDE
Traffic Manager API specifies non-PPS shaping rates in kbps and burst sizes in
bytes. Before this check, port shaping was disabled with `max_rate=10003999`,
`max_burst_size=9216`, and `provisioning=UPPER`. The requested rate was
5000000 kbps; hardware readback normalized it to 5001999 kbps (about
5.002 Gbit/s). Shaping was then enabled, leaving the burst size unchanged.
The 5G shaper remains enabled for subsequent experiments.

One 10-second CUBIC flow from 9/0 to 9/2 achieved 4.71 Gbit/s with 97
retransmits. Two simultaneous 10-second flows achieved:

| Flow | Sender bitrate | Retransmits |
| --- | ---: | ---: |
| 9/0 → 9/2, port 5201 | 2.41 Gbit/s | 107 |
| 9/1 → 9/2, port 5202 | 2.30 Gbit/s | 72 |
| Aggregate | 4.71 Gbit/s | 179 |

BFRT port and queue counters are cumulative; these are deltas between
snapshots surrounding each test. The egress port's `$OctetsTransmittedTotal`
and queue 0 (`pg_id=1`, `pg_queue=16`) drop counter were:

| Test | Port 9/2 TX bytes before → after | TX-byte delta | Queue 0 drops before → after | Drop delta |
| --- | ---: | ---: | ---: | ---: |
| Single 9/0 flow | 280,659,076,880 → 286,831,292,495 | 6,172,215,615 | 521 → 618 | 97 |
| Two concurrent flows | 286,831,292,495 → 293,007,292,847 | 6,176,000,352 | 618 → 797 | 179 |

The traffic mapped to queue 0; queue 1–7 counters remained zero. The queue's
24,264-cell watermark was already present before these tests and did not
increase; post-test current usage was zero. Treat this as a first shaper and
counter smoke check, not a time-series measurement or a repeated fairness
result. Both temporary iperf3 listeners were stopped after testing; the
controller (`./contrl_test`, PID 9975) remained running.

## Notes

The unshaped baseline and the controlled-shaper checks are separate
experiments. The initial unshaped single-flow and simultaneous-flow
measurements above are single runs; the dedicated unshaped single-flow repeat
has five runs per sender. The controlled-shaper measurements are one run per
scenario. They establish that the 5 Gbit/s output cap and cumulative counter
sampling work, not a controlled congestion-control comparison.

The temporary foreground iperf3 server on port 5201 was stopped after the
repeats; `ss -ltnp | grep ':5201'` found no remaining listener.

The controller build succeeded with existing `-Wincompatible-pointer-types`
warnings for `bf_rt_table_from_name_get` handle arguments; the controller
initialized successfully and programmed all four forwarding tables.
