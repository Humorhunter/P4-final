# HPCC live flow demonstration

This opt-in panel follows one flow from sending through INT feedback to H3
receipt while a second flow competes for the same bottleneck. It is designed
for an interactive tmux terminal on P4-101 and does not change ordinary
campaign runs.

## Safety and prerequisites

- Do not start the demo while another controller or experiment owns the switch
  pipeline, queue configuration, or BFRT. Confirm the active controller has
  been stopped or coordinated by the operator first. The existing `hpcc_ctrl`
  process must remain untouched until that approval is given.
- Build/deploy the updated `agent.py` and `hpcc_630.cpp` to H1, H2, and H3 using
  the experiment's existing deployment workflow. Confirm all three workers
  report the same expected plan and HPCC binary before running.
- Run from the assigned experiment directory as the account required by the
  workflow, in an interactive tmux pane. The existing order 131 must remain
  available and its plan/input hashes must pass the normal preflight.

## Run

Use the active shared checkout at
`/home/cx-li23/p4-final/docs/experiments/2026-12-15-twohop-630`. Follow
[the deployment steps](REPRODUCE.md) with a fresh window name. Both
`session1` and `live1216` are closed. Keep their finish markers intact.
Wait for `EXPERIMENT_READY`, deploy the matching bundle, then start the
local viewer and SSH relay below **before** sending traffic. Set `WINDOW`
on both machines to the name of the same newly opened window.

```bash
python3 -B campaign.py "${WINDOW:?set the active window name}" 131 --watch-flow 1 --stop-on-error
```

Order 131 is the HPCC fairness case: flow 1 and flow 2 send concurrently to
H3 over the first-hop shared bottleneck. Each is a 1 GiB flow. Change the
selected target with `--watch-flow 2`; the other flow remains the background
competitor. The command prints the demo path on completion. Under
`runs/<window>/demo/<run-id>/`, `panel.jsonl` stores the actual terminal
frames and sample times. The adjacent `r131-<run-id>/` contains raw logs and
the normal delivery checks. No demo appears under benchmark `records/`.
Stop all three idle workers and close the window per REPRODUCE.md. Check the
restored state before returning the device.

## Reading the panel

- **ACKed bytes, target, window, utilization, and retransmissions** come
  from each sender. Target is window / configured RTT in Mb/s.
- **ACK-echoed INT q1/q2 and capacities** are the queue/capacity observations
  carried back to HPCC in ACKs. The panel reports each hop as
  `min·avg·max` over the most recent 250 ms of control-trace samples instead of
  a single held row, so short peaks are not lost between polls. They are
  distinct from the switch's independent BFRT sample.
- **H3 received bytes** come from the receiver-side HPCC series. The receive
  rate uses changes in bytes and H3 timestamps across two distinct snapshots.
- **Five live charts** are drawn from the same 250 ms frames: H3 receive rate;
  flow 1 first-hop queue `min/avg/max`; flow 2 first-hop queue `min/avg/max`;
  both send windows; and the two-hop (`q1/q2`) INT feedback of both flows.
  Values are additionally smoothed with a 4-frame (about 1 s) moving average,
  while the sampling cadence stays at 250 ms.
- **BFRT egress queue** reports usage, watermark, cumulative drops and the
  wrapping 32-bit TX byte register for
  the configured H3 bottleneck queue (index 196 for hop 1; index 134 for hop 2).
- The panel polls at 250 ms. HPCC CSV traces are flushed every 50 ms only when
  the opt-in live environment flag is set; normal benchmark buffering is
  unchanged. Each poll reads a bounded tail; the host returns the newest
  complete row per flow plus q1/q2 `min·avg·max` over samples in the last
  250 ms, so the display aggregates the control trace rather than holding one
  row. Each host returns at most one response frame. STALE flags an
  unfinished flow whose latest sample is over 350 ms old. DONE preserves
  the last sender timestamp. An ACK and the H3 series are asynchronous.

Run the offline panel test with:

```bash
python3 -B -m unittest test_flow_panel.py test_live_agent.py
```

## Inspect a recording

Set `RUN` to the directory printed after `DEMO SAVED`. No hardware is needed.

```bash
python3 -B check_panel.py "$RUN"/r131-* "$RUN/panel.jsonl"
python3 -B replay_panel.py "$RUN/panel.jsonl" --speed 0.5
python3 -B viewer.py "$RUN/panel.jsonl" --export "$RUN/replay.html"
```

For a historical reconstruction, unpack the archived data first and run
`python3 -B replay_panel.py runs/session1/records/r131-1`. This uses the
saved trace timestamps, without live flush or network delays. Keep this
separate from the captures taken during an actual demonstration.

On the presentation laptop, `python3 -B viewer.py panel.jsonl` serves only
the dashboard and an event stream on an ephemeral loopback port for three
minutes. Feed the JSONL file from the running terminal via a read-only SSH
stream. A sibling `panel.done` ends streaming and enables playback. The
exported HTML requires neither a server nor a network connection.

For live viewing, start the viewer and the relay in separate local terminals
before launching a demonstration. Both commands use a fresh local filename.
Open the loopback URL printed by the viewer. Pass the actual window name
and the SSH destination already configured for your assigned switch.

```bash
python3 -B viewer.py "$WINDOW.jsonl"
python3 -B follow.py "${WINDOW:?set the active window name}" "$WINDOW.jsonl" ssh "$SWITCH"
```

For SSH destinations without an alias, add the usual port and key options
after `ssh`. When the relay has finished, save a standalone replay with
`python3 -B viewer.py "$WINDOW.jsonl" --export "$WINDOW.html"`. Refreshing
the local page within the three-minute server lifetime also opens playback.
If the stream stalls, the browser marks the pause and retains the last frame.

## Verified hardware capture on 2026-12-16 (Beijing time)

The active checkout retains `runs/live1216/demo/1797362180869317581/`.
No switch access or workers are needed to review a copy of this folder.

```bash
RUN=runs/live1216/demo/1797362180869317581
python3 -B check_panel.py "$RUN"/r131-* "$RUN/panel.jsonl"
python3 -B viewer.py "$RUN/panel.jsonl" --export replay-131.html
```

Both flows delivered 1 GiB. The last sender ACK samples were 10.242 s and
10.614 s. The capture includes receiver shutdown through 12.858 s. The 53
frames matched 208 host records and 53 independent queue readings with no
poll errors. The median/p95 sample spacing was 250.136/256.211 ms. These
intervals measure collection on the switch, not browser display latency.
The three demo workers were stopped and the baseline readback was identical
before and after the run. This demonstration is separate from the benchmark.
