# CUBIC Baseline

CUBIC is provided by the Linux TCP stack; this project does not reimplement the congestion-control algorithm. The initial baseline uses `iperf3` TCP traffic and the P4 forwarding/control-plane source copied into this directory.

## Verify endpoint support

On each endpoint:

```sh
sysctl net.ipv4.tcp_congestion_control
iperf3 --version
```

The expected congestion-control value is `cubic`.

## Run a TCP baseline

On the receiver:

```sh
iperf3 -s -B <receiver-data-plane-IP>
```

On each sender:

```sh
iperf3 -c <receiver-data-plane-IP> -t 10 -i 1 --get-server-output
```

Use the verified data-plane IP, not an address assumed from the terminal management network. Record the endpoint mapping, switch port counters, queue observations, and test output alongside each run.

## P4 source

`switch/` and `ctrl/` contain the copied P4 and control-plane sources. `Makefile` expects the Tofino SDE environment (`SDE_INSTALL`) to be configured before building. Do not load a new pipeline or alter port configuration until the data-plane path and current switch state are verified.
