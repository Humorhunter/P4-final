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

## Notes

The initial single-flow and simultaneous-flow measurements above are single
runs; the dedicated single-flow repeat now has five runs per sender. Switch
port counters and queue occupancy were not collected, so the results establish
basic CUBIC throughput and provide an initial repeatability check, not a
controlled congestion-control comparison.

The temporary foreground iperf3 server on port 5201 was stopped after the
repeats; `ss -ltnp | grep ':5201'` found no remaining listener.

The controller build succeeded with existing `-Wincompatible-pointer-types`
warnings for `bf_rt_table_from_name_get` handle arguments; the controller
initialized successfully and programmed all four forwarding tables.
