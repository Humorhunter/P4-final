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

From `docs/experiments/2026-12-15-twohop-630`:

```bash
python3 -B campaign.py session1 131 --watch-flow 1
```

Order 131 is the HPCC fairness case: flow 1 and flow 2 send concurrently to
H3 over the first-hop shared bottleneck. Each is a 1 GiB flow. Change the
selected target with `--watch-flow 2`; the other flow remains the background
competitor. Watch mode creates a fresh attempt even if order 131 already has a successful archive, so prior records are preserved. The campaign still completes and archives the normal run records.

## Reading the panel

- **ACKed bytes, rate, window, utilization, and retransmissions** come from the
  selected flow's HPCC control trace at its sender.
- **ACK-echoed INT q1/q2 and capacities** are the queue/capacity observations
  carried back to HPCC in ACKs. They are distinct from the switch's independent
  BFRT sample.
- **H3 received bytes** come from the receiver-side HPCC series.
- **BFRT egress queue** reports current usage, watermark, drops, and bytes for
  the configured H3 bottleneck queue (index 196 for hop 1; index 134 for hop 2).
- The panel polls at 250 ms. HPCC CSV traces are flushed every 50 ms only when
  the opt-in live environment flag is set; normal benchmark buffering is
  unchanged.

Run the offline panel test with:

```bash
python3 -B -m unittest test_flow_panel.py test_live_agent.py
```

No on-switch demo has been run as part of this code change; hardware execution
requires the safety checks above.
