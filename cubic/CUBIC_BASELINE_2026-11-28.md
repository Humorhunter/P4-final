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

## Simultaneous two-sender result

Two 10-second clients ran concurrently to the receiver, using ports 5201 and
5202 to keep the server instances separate.

| Flow | Sender bitrate | Retransmits |
| --- | ---: | ---: |
| 9/0 → 9/2, port 5201 | 4.08 Gbit/s | 244 |
| 9/1 → 9/2, port 5202 | 5.38 Gbit/s | 277 |
| Aggregate | 9.46 Gbit/s | — |

The two temporary `iperf3` server processes were stopped after the test.

## Notes

These are initial single-run measurements, not statistically repeated results.
Switch port counters and queue occupancy were not collected, so this run only
establishes the CUBIC forwarding baseline and end-to-end throughput.

The controller build succeeded with existing `-Wincompatible-pointer-types`
warnings for `bf_rt_table_from_name_get` handle arguments; the controller
initialized successfully and programmed all four forwarding tables.
