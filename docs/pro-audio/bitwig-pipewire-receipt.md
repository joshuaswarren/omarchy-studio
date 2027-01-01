# Bitwig Studio PipeWire low-latency receipt

**Measured: 1.333 ms virtual round-trip latency at 48 kHz / 64 frames, with zero JACK
callback xruns in three 8-second passes.** This reuses the
[2026-12-29 measurement](../../receipts/2026-12-29-bitwig-pipewire-latency.md) from
[PR #94](https://github.com/joshuaswarren/omarchy-studio/pull/94); it is not a new run.

The test ran Bitwig Studio 6.0.11 (rev `160070`) under Xvfb on an x86_64 UM250
(Debian 12 container, Linux `7.0.14-36-pve`), with PipeWire-JACK `1.4.2` and no
hardware interface. `jack_iodelay` sent the probe through Bitwig's dry input monitor
and a virtual `TestLoop` JACK pass-through. The full receipt records the route,
software versions and exact commands.

## Buffer and quantum settings

- **Bitwig:** Settings → Audio → **JACK**, device **TestLoop**, block size **`auto`**.
  In this tested release, `auto` resolves at engine startup. The operator forced
  the PipeWire clock before launching Bitwig and relaunched it for each pair.
- **PipeWire:** `clock.force-rate` and `clock.force-quantum` set the requested rate
  and quantum. The [reproduction procedure](../bitwig-pipewire-latency.md#run-and-restore)
  explains how to set these and restore the saved values. The JSON's `env.quantum`
  and `env.rate` are nominal settings, not the active forced clock. The `xrunc`
  client's `runs[].bufsize` and `runs[].rate` are the JACK graph readbacks during
  measurement, not a separate Bitwig settings dump.

| Forced rate | Forced quantum / JACK buffer readback | Measured RTL per pass | JACK xruns | Raw evidence |
| ---: | ---: | :--- | ---: | :--- |
| 48,000 Hz | 64 frames | 1.333 / 1.333 / 1.333 ms | 0 | [JSON](../../receipts/pipe-audio/virtual-48000-64/2026-12-29-bitwig-rtl.json) · [results](../../receipts/pipe-audio/virtual-48000-64/2026-12-29-bitwig-rtl.results.txt) |
| 48,000 Hz | 128 frames | 2.667 / 2.667 / 2.667 ms | 0 | [JSON](../../receipts/pipe-audio/virtual-48000-128/2026-12-29-bitwig-rtl.json) · [results](../../receipts/pipe-audio/virtual-48000-128/2026-12-29-bitwig-rtl.results.txt) |
| 44,100 Hz | 128 frames | 2.902 / 2.903 / 2.902 ms | 0 | [JSON](../../receipts/pipe-audio/virtual-44100-128/2026-12-29-bitwig-rtl.json) · [results](../../receipts/pipe-audio/virtual-44100-128/2026-12-29-bitwig-rtl.results.txt) |

All nine rate/buffer readbacks matched the forced settings. The 64-frame run
with the largest frame count read **64.002 frames**: one graph cycle to
measurement precision. The 128-frame runs are comparison data, not 64-frame passes.

## CI low-latency check

[`tests/test_bitwig_low_latency.py`](../../tests/test_bitwig_low_latency.py) runs in
Docs lint and links. It checks all three runs per setting against the JSON and
results files, verifies the per-run buffer/rate and one-cycle RTL, and replays
`benchmarks/gate.sh A2.3`. The 64-frame evidence passes the numerical bar
(**< 6.5 ms and zero xruns**); the 128-frame files contain no eligible rows.
Negative cases check that slow, incomplete or flagged runs cannot pass.

CI replays the committed evidence; it does not start Bitwig or remeasure RTL.
No cable, converters or USB queues were in the measured path. Audible dropouts
and recording alignment were not assessed. The physical A2.1/A2.3 gates and
10-minute A5.2 live-input soak in [GATES.md](../../GATES.md) remain open.
